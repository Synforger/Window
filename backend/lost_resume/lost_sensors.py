"""Reads what the lost resume needs about a tab: what tmux says of its pane, the conversation a reopening would bring
back and what its record says. Blocking (tmux, the process table, files): callers on the event loop run it in a thread.

The conversation read is the one `session_resolver.reopen_claude_sid` names, so that what is judged is what would be
opened; while a claude runs it is the record bound to it.

Used by `lost_patrol.py`; the judgements are `lost_judgement.py`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path

import backend.jsonl.jsonl_watcher as jsonl_watcher
from backend._common.lost_mark import LostMark
from backend._common.state import SessionDef, sessions_meta
from backend.account_hold.hold_mail import account_to_run_on, no_account_clear
from backend.account_hold.hold_settings import HoldRule
from backend.account_hold.hold_tabs import account_of
from backend.account_hold.new_conversation_account import shell_runs_command
from backend.child_watch.child_memo import DONE, STUCK, memo_state
from backend.child_watch.child_work import memo_of
from backend.jsonl.resolver import resolve_jsonl
from backend.lost_resume.lost_judgement import ABSENT, MAX_AGE_SEC, PRESENT, STARTING, UNKNOWN, Delivery, Sighting
from backend.permission_window import window_state
from backend.sleep import sleep_judgement
from backend.sleep.record_facts import RecordFacts
from backend.sleep.sleep_sensors import claude_started_at, gather, record_facts_of
from backend.sleep.sleeper import is_falling_asleep
from backend.terminal import input_ready, pane_order, tab_waking
from backend.terminal.new_conversation import owed_first_message
from backend.terminal.pty_discover import PaneState, look_for_claude, scan_panes
from backend.terminal.session_resolver import reopen_claude_sid, takes_asks

logger = logging.getLogger(__name__)

# A booking does not hold the message back: a cron job comes back with the conversation and would do so for good.
_BOOKINGS = frozenset({sleep_judgement.WAKEUP_SCHEDULED, sleep_judgement.CRON_SCHEDULED})


@dataclass(frozen=True)
class Seen:
    """A tab with no mark as read: the sighting to judge, and the conversation its facts are of ("" when none)."""
    sighting: Sighting
    claude_sid: str = ""


def panes_of(session_ids: list[str]) -> dict[str, PaneState]:
    """What tmux says of the panes of many tabs, from one look."""
    return scan_panes(session_ids)


def claude_of(session_id: str, pane: PaneState | None) -> str:
    """`STARTING` while a launch or a wake is under way in the tab, else what the look at its pane says."""
    if (not input_ready.is_ready(session_id) or input_ready.launching(session_id)
            or pane_order.is_deciding_launch(session_id) or tab_waking.running(session_id) is not None):
        return STARTING
    if pane is None or pane.runs_claude is None:
        return UNKNOWN
    return PRESENT if pane.runs_claude else ABSENT


def _record_of(session_id: str, claude: str) -> Path | None:
    """The record of the conversation the tab runs, or would reopen; None when it has none that can be found."""
    bound = jsonl_watcher.get_jsonl_for(session_id)
    if claude == PRESENT:
        return bound
    claude_sid = reopen_claude_sid(session_id)
    if claude_sid is None:
        return None
    if bound is not None and bound.stem == claude_sid:
        return bound
    folder = resolve_jsonl(session_id, prefer="project_dir")
    record = folder / f"{claude_sid}.jsonl" if folder is not None else None
    return record if record is not None and record.is_file() else None


def _facts(record: Path) -> RecordFacts | None:
    try:
        return record_facts_of(record)
    except OSError:
        logger.debug("lost resume: a record could not be read: %s", record)
        return None


def _child_memo(meta: SessionDef) -> str:
    return memo_state(memo_of(meta)) if meta.child else ""


def see(meta: SessionDef, pane: PaneState | None, now: float) -> Seen:
    """Read a tab with no mark. The record is read only for a tab with no claude that nothing else holds back, and only
    when it was written within `MAX_AGE_SEC` (an older one is not looked for). tmux is asked about the shell only for a
    tab that what is kept in memory and in files does not leave alone anyway."""
    claude = claude_of(meta.id, pane)
    if claude != ABSENT:
        return Seen(Sighting(claude=claude, facts=None))
    owed = owed_first_message(meta)
    tried = meta.new_conversation if owed else None
    held_back = dict(
        owes_new_message=owed, new_conversation=meta.new_conversation is not None,
        new_tries=tried.tries if tried else 0, new_first_tried_at=tried.first_tried_at if tried else None,
        new_tried_at=tried.tried_at if tried else None, new_gave_up=bool(tried and tried.gave_up),
        gated=owed and no_account_clear(meta.id),       # starting a new conversation does not look at the line itself

        asleep=meta.sleep is not None, held=meta.held_at is not None,
        launch_owed=meta.launch_owed, takes_asks=takes_asks(meta.id), child=meta.child,
        parent_known=meta.parent_id in sessions_meta, memo_state=_child_memo(meta),
        owes_carry_on=meta.owes_carry_on,
        asked_to_stop=meta.pause_asked_at is not None or meta.hold_asked_at is not None)
    record = None
    if not owed:                                        # what is owed a first message is started whatever it said
        if (meta.new_conversation is not None or meta.sleep is not None or meta.held_at is not None
                or meta.launch_owed or held_back["takes_asks"]
                or meta.child and (held_back["memo_state"] in (DONE, STUCK) or not held_back["parent_known"])):
            return Seen(Sighting(claude=claude, facts=None, **held_back))
        record = _fresh_record(meta.id, claude, now)
        if record is None:
            return Seen(Sighting(claude=claude, facts=None, **held_back))
    held_back["shell_busy"] = shell_runs_command(meta.id)
    facts = _facts(record) if record is not None and not held_back["shell_busy"] else None
    if facts is None:
        return Seen(Sighting(claude=claude, facts=None, **held_back))
    told = meta.child and meta.stop_told_at is not None and meta.stop_told_at == facts.last_row_at
    return Seen(Sighting(claude=claude, facts=facts, parent_told=told, **held_back), record.stem)


def _fresh_record(session_id: str, claude: str, now: float) -> Path | None:
    """`_record_of`, when it was written within `MAX_AGE_SEC`."""
    record = _record_of(session_id, claude)
    try:
        return record if record is not None and now - record.stat().st_mtime <= MAX_AGE_SEC else None
    except OSError:
        return None


def with_sleep(tab: Delivery, meta: SessionDef) -> Delivery:
    """`tab` with what the tab's record says of its sleep: whether the account hold stopped it, which only the operator or
    the hold's patrol ends. A sleep alone says nothing of why, so a sleeping tab with a mark is woken like any other (a
    sleep by hand takes the mark off itself, `sleep/sleeper.py`). Read on the event loop, where the hold marks a tab in
    the same step as its sleep ends; a tab falling asleep reads as one that is not known."""
    if is_falling_asleep(meta.id):
        return replace(tab, claude=UNKNOWN)
    return replace(tab, held=meta.held_at is not None)


def delivery_of(meta: SessionDef, mark: LostMark, pane: PaneState | None, *, found_this_look: bool, rows: list[dict],
                hold_rules: dict[str, HoldRule], now: float) -> Delivery:
    """Read a tab with the mark `mark`. A record that cannot be read just now reads as a tab that is not known, which
    waits (and is given up on in the end). A tab asked for a new conversation has left the one the mark is of."""
    claude = claude_of(meta.id, pane)
    if meta.new_conversation is not None:
        return Delivery(claude=claude, claude_sid="", facts=RecordFacts(), found_this_look=found_this_look)
    record = _record_of(meta.id, claude)
    facts = _facts(record) if record is not None else None
    if record is None or facts is None:
        return Delivery(claude=UNKNOWN, claude_sid=mark.claude_sid, facts=RecordFacts(),
                        found_this_look=found_this_look)
    started, answering, at_break = 0.0, False, False
    if claude == PRESENT:
        pid = look_for_claude(meta.id).pid
        started = claude_started_at(pid) if pid is not None else 0.0
        if pid is not None:
            answering, at_break = _turn_of(meta.id, facts)
    return Delivery(
        claude=claude, claude_sid=record.stem, facts=facts, claude_started_at=started,
        found_this_look=found_this_look, reported=meta.child and _child_memo(meta) in (DONE, STUCK),
        window_open=window_state.is_open(meta.id), shell_busy=claude == ABSENT and shell_runs_command(meta.id),
        # with no account named there is no line to be at (= the gate the message goes through says the same)
        gated=account_of(meta) is not None and account_to_run_on(meta, rows, hold_rules, now) is None,
        answering=answering, at_break=at_break)


def _turn_of(session_id: str, facts: RecordFacts) -> tuple[bool, bool]:
    """Whether the claude that runs is answering, and whether it is between turns: the sleep's judgement asked by hand,
    without the bookings."""
    limited = facts.limit_stop is not None
    read = gather(session_id, 0, by_hand=True, stopped_by_limit=limited, ignoring=_BOOKINGS)
    at_break = not sleep_judgement.judge(read, 0, by_hand=True, stopped_by_limit=limited, ignoring=_BOOKINGS)
    return bool(read.turn_open), at_break
