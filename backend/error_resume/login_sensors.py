"""Reads what the login resume needs about the tabs: which stand at a login error, and how each one stands. Blocking (the
records, the memos, the process table, the terminal, the usage log); the patrol runs it in a thread.

Used by `login_patrol.py`.
"""
from __future__ import annotations

from dataclasses import dataclass

from backend._common.state import SessionDef, sessions_meta
from backend.account_fallback.fallback_sensors import read_tab_break
from backend.child_watch.child_memo import DONE, memo_state
from backend.child_watch.child_work import memo_of
from backend.error_resume.error_sensors import facts_of_tab
from backend.error_resume.login_judgement import TabState, is_login_stop
from backend.sleep.record_facts import ErrorStop
from backend.sleep.sleep_judgement import PERMISSION_OPEN, TURN_OPEN, VOICE_CALL
from backend.tab_stop.tab_login import account_of_tab
from backend.terminal.pty_discover import claude_in_pane, claude_pid_in_pane
from backend.terminal.runner import read_input_box
from backend.terminal.session_resolver import takes_asks
from backend.usage.usage import read_all_rate_limits_tail

# What keeps a message from being typed. A booked wake-up, a cron job or a command in the background do not: the
# message goes to the claude that holds them, which is not started again.
_IN_THE_MIDDLE = frozenset({TURN_OPEN, PERMISSION_OPEN, VOICE_CALL})


@dataclass(frozen=True)
class LoginStop:
    """A tab whose conversation ends in a login error."""
    meta: SessionDef
    stop: ErrorStop


def standing_login_stops() -> list[LoginStop]:
    """Every tab that stands at a login error, the newest error first."""
    found = []
    for meta in list(sessions_meta.values()):
        facts = facts_of_tab(meta)
        if facts is not None and is_login_stop(facts.blocked_stop):
            found.append(LoginStop(meta, facts.blocked_stop))
    return sorted(found, key=lambda item: item.stop.at, reverse=True)


def stop_of_tab(meta: SessionDef) -> ErrorStop | None:
    """The blocking error the tab's conversation ends in, read now."""
    facts = facts_of_tab(meta)
    return None if facts is None else facts.blocked_stop


def answered_at(meta: SessionDef) -> float | None:
    """When the newest turn of the tab that got an answer began."""
    facts = facts_of_tab(meta)
    return None if facts is None else facts.last_ok_turn_at


def _answering_account(meta: SessionDef, now: float) -> str | None:
    """The account the tab would answer on if it were typed to now, None when it may not run. The usage is read here,
    so each call judges on what the log says now. A tab whose own account is at its line is not moved to another one
    for this message; going back to the account it belongs to is allowed. Imported here, as `error_sensors` does: the
    account hold imports the account fallback, which sends its messages through the message route."""
    from backend.account_hold.hold_mail import account_to_run_on  # noqa: PLC0415
    from backend.account_hold.hold_settings import read_rules as read_hold_rules  # noqa: PLC0415
    account = account_to_run_on(meta, read_all_rate_limits_tail(), read_hold_rules(), now)
    return account if account in (account_of_tab(meta), meta.fallback_from) else None


def tab_state(meta: SessionDef, now: float) -> TabState:
    """How the tab stands now."""
    claude_runs = meta.sleep is None and claude_pid_in_pane(meta.id) is not None
    is_unknown = meta.sleep is None and not claude_runs and claude_in_pane(meta.id) is not False
    # None is an input box that cannot be read: nothing is typed, and the next look asks again
    words = read_input_box(meta.id) if claude_runs else None if is_unknown else ""
    return TabState(
        takes_asks=takes_asks(meta.id), reported=meta.child and memo_state(memo_of(meta)) == DONE,
        held=meta.held_at is not None, owes_other=meta.owes_carry_on or bool(meta.kept_messages),
        account=_answering_account(meta, now),
        busy=claude_runs and not _IN_THE_MIDDLE.isdisjoint(read_tab_break(meta.id).blocked_by),
        typing=words is None or words.strip() != "")
