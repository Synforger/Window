"""The lost resume patrol: looks over the tabs for one whose claude went away in the middle of its work, keeps the
stop as the tab's `lost` mark, starts the claude again in the same conversation and tells it what was cut off; a tab
that could not be told is reported once, to its parent (a child) or to the operator. See
`docs/reference/lost-resume.md`.

The first look is made as soon as the backend starts and only finds: the marks are written before anything else types
into those tabs. After it the looks come on the rollover's interval and also deliver. Starting a claude takes minutes,
so up to `WAKE_SLOTS` are started at once, the next as soon as one ends (`wake_line.py`), and a look does not wait for
them, nor for a message to a running tab. A tab that could not be told stays marked until someone was told of it.

A tab is claimed while it is told, and read and judged again inside the claim. The account move a start may need is made
before the claim, since it claims the tab itself. The message is counted in the mark before it is typed (write-ahead).

A tab whose next conversation is still to be opened with words its record keeps (`terminal/new_conversation.py`, a
rollover cut off half way) is started with them, without a claim, once two looks in a row found no claude there.

The judgement is `lost_judgement.py`, read through `lost_sensors.py`.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Coroutine
from dataclasses import replace

from backend._common.lost_mark import LostMark
from backend._common.state import SessionDef, save_sessions_meta, sessions_meta
from backend.account_hold.hold_settings import HoldRule
from backend.account_hold.hold_settings import read_rules as read_hold_rules
from backend.accounts.client_message import send_to_tab
from backend.accounts.tab_claim import claimed
from backend.child_watch.watch_judgement import LOST, NOT_STARTED
from backend.child_watch.watch_patrol import tell_parent
from backend.lost_resume import lost_sensors
from backend.lost_resume.lost_envelope import gave_up_words, lost_resume_envelope, not_started_words
from backend.lost_resume.lost_judgement import (
    DELIVERED,
    DROP,
    GIVE_UP,
    GIVE_UP_NEW,
    GIVE_UP_SEC,
    MARK,
    ABSENT,
    PRESENT,
    SEND,
    START_NEW,
    STARTING,
    WAIT,
    WAKE,
    Delivery,
    Waking,
    deliver,
    find,
    mark_of,
)
from backend.lost_resume.wake_line import WakeLine
from backend.push.push import broadcast_push, notification_title_for
from backend.rollover.rollover import TICK_SEC
from backend.sleep.sleep_patrol import machine_is_short_of_memory
from backend.terminal import pane_refusal
from backend.terminal.new_conversation import start_owed_conversation
from backend.terminal.pty_discover import PaneState
from backend.terminal.receipt import Stage
from backend.terminal.session_resolver import move_before_reopening
from backend.usage.usage import read_all_rate_limits_tail

logger = logging.getLogger(__name__)


def new_wake_line() -> WakeLine:
    """The line of tabs to start, with nothing under way."""
    return WakeLine(short_of_memory=lambda: machine_is_short_of_memory())


_wakes = new_wake_line()
# The running tabs being told.
_sending: dict[str, asyncio.Task] = {}
# The tabs the last look found with no claude and a first message still owed.
_owed_absent: set[str] = set()


async def _find(meta: SessionDef, pane: PaneState | None, now: float) -> str | None:
    """Look at a tab with no mark and keep its stop when it was cut off. → `MARK` when it was marked, `START_NEW` when
    its new conversation is to be started, `GIVE_UP_NEW` when that start is over, else None."""
    seen = await asyncio.to_thread(lost_sensors.see, meta, pane, now)
    sighting = replace(seen.sighting, absent_before=meta.id in _owed_absent)
    if sighting.owes_new_message and sighting.claude == ABSENT:
        _owed_absent.add(meta.id)
    else:
        _owed_absent.discard(meta.id)
    answer = find(sighting, meta.lost_given_up, now)
    if answer in (START_NEW, GIVE_UP_NEW):
        return answer
    if answer != MARK or sessions_meta.get(meta.id) is not meta or meta.lost is not None:
        return None
    meta.lost = mark_of(seen.claude_sid, seen.sighting.facts, now)
    save_sessions_meta()
    logger.info("lost resume: found session=%s stop=%s tasks=%d bookings=%d child=%d", meta.id, meta.lost.stop,
                len(meta.lost.tasks), len(meta.lost.bookings), meta.child)
    return MARK


async def _read(meta: SessionDef, mark: LostMark, pane: PaneState | None, *, first: bool, rows: list[dict],
                hold_rules: dict[str, HoldRule]) -> tuple[Delivery, str]:
    """Read a marked tab and judge it."""
    now = time.time()
    tab = await asyncio.to_thread(lost_sensors.delivery_of, meta, mark, pane, found_this_look=first, rows=rows,
                                  hold_rules=hold_rules, now=now)
    tab = lost_sensors.with_sleep(tab, meta)
    return tab, deliver(tab, mark, now)


async def _pane_of(session_id: str) -> PaneState | None:
    return (await asyncio.to_thread(lost_sensors.panes_of, [session_id])).get(session_id)


def _settle(meta: SessionDef) -> None:
    """The conversation holds the message: the mark is over, and so are the debts the message stood for."""
    meta.lost = None
    meta.owes_carry_on = False
    meta.pause_asked_at = None
    meta.hold_asked_at = None
    save_sessions_meta()
    logger.info("lost resume: told session=%s", meta.id)


def _drop(meta: SessionDef, mark: LostMark) -> None:
    meta.lost = None
    save_sessions_meta()
    logger.info("lost resume: the stop no longer stands session=%s stop=%s", meta.id, mark.stop)


async def _give_up(meta: SessionDef, last_row_at: float | None) -> None:
    """Stop trying, once the parent of a child or the operator was told; a parent that cannot be told now is told at a
    later look. The mark stays until then."""
    with claimed(meta.id) as mine:
        if not mine or meta.lost is None:
            return
        mark = meta.lost
        told = await _report_unstarted(meta, "lost", reason=LOST, row_at=last_row_at or mark.stopped_at,
                                       since=mark.found_at, words=gave_up_words(mark))
        if told is None:
            return
        meta.lost_given_up = mark.stop
        meta.lost = None
        save_sessions_meta()
    logger.info("lost resume: gave up session=%s stop=%s sent_count=%d told=%s", meta.id, mark.stop, mark.sent_count,
                told)


def _note_try(meta: SessionDef, now: float) -> None:
    """Count a try to start the tab's new conversation before it is made (write-ahead)."""
    mark = meta.new_conversation
    if mark is None:
        return
    meta.new_conversation = replace(mark, tries=mark.tries + 1, first_tried_at=mark.first_tried_at or now, tried_at=now)
    save_sessions_meta()


async def _start_new(meta: SessionDef) -> bool:
    """Start the tab's new conversation, for the try `_note_try` counted. A try that typed nothing because the pane could
    not be read is taken off the count, so that a loaded machine does not spend the tries on nothing; its times stay.
    → whether the words are on their way."""
    counted = meta.new_conversation
    started = time.monotonic()
    on_its_way = await start_owed_conversation(meta.id)
    if (not on_its_way and counted is not None and counted.tries and meta.new_conversation == counted
            and pane_refusal.since(meta.id, started)):
        meta.new_conversation = replace(counted, tries=counted.tries - 1)
        save_sessions_meta()
    return on_its_way


async def _give_up_new(meta: SessionDef) -> None:
    """Stop trying to start the tab's new conversation, once the parent of a child or the operator was told. The words
    stay in the record: the next message to the tab opens the conversation with them."""
    with claimed(meta.id) as mine:
        mark = meta.new_conversation
        if not mine or mark is None or mark.gave_up or mark.first_tried_at is None:
            return
        told = await _report_unstarted(meta, "new_conversation", reason=NOT_STARTED, row_at=mark.first_tried_at,
                                       since=mark.first_tried_at, words=not_started_words(mark.tries))
        if told is None or meta.new_conversation is None:       # heard from meanwhile: the conversation has begun
            return
        meta.new_conversation = replace(meta.new_conversation, gave_up=True)
        save_sessions_meta()
    logger.info("lost resume: gave up on the new conversation session=%s tries=%d told=%s", meta.id, mark.tries, told)


async def _report_unstarted(meta: SessionDef, held_in: str, *, reason: str, row_at: float, since: float,
                            words: str) -> str | None:
    """Say that the tab could not be carried on. → who was told, or None when nothing reached anyone yet.

    held_in: the field of the tab that holds the mark given up on (`lost` or `new_conversation`)
    reason:  why the parent of a child is told it stopped; `row_at` names that stop, so it is told once
    since:   when the trying began: the operator is told for a child whose parent could not be for `GIVE_UP_SEC` since
    words:   the body of the push to the operator

    A backend stopped half way does not say it twice: what was about to be sent is written before it is."""
    if meta.child and meta.parent_id in sessions_meta:
        # False also when this stop was told already: `stop_told_at` then holds it
        if await tell_parent(meta, row_at, reason) or meta.stop_told_at == row_at:
            return "parent"
        if time.time() - since < GIVE_UP_SEC:
            return None
    mark = getattr(meta, held_in)           # read after the wait: the mark may be gone
    if mark is None:
        return None
    if mark.operator_told_at is None:
        setattr(meta, held_in, replace(mark, operator_told_at=time.time()))
        save_sessions_meta()
        try:
            await broadcast_push(words, notification_title_for(meta.id), meta.id)
        except Exception:
            setattr(meta, held_in, mark)
            save_sessions_meta()
            raise
    return "operator"


async def _send(meta: SessionDef) -> Stage | None:
    """Type the message that tells the tab. It is counted in the mark before the typing (write-ahead), so that a backend
    stopped in the middle does not type it again at once; a message the client's gate refused is not counted, nor one
    not typed because the pane could not be read, so that a loaded machine does not spend the tries on nothing.
    → how the typing went, None when the mark was gone."""
    before = meta.lost
    if before is None:
        return None
    meta.lost = replace(before, sent_at=time.time(), sent_count=before.sent_count + 1)
    save_sessions_meta()
    started = time.monotonic()
    stage = await send_to_tab(meta.id, lost_resume_envelope(before))
    if meta.lost is None:
        return stage
    if stage is Stage.GATED:
        meta.lost = replace(meta.lost, sent_at=before.sent_at, sent_count=before.sent_count)
    elif stage is Stage.NOT_TYPED and pane_refusal.since(meta.id, started):
        meta.lost = replace(meta.lost, sent_at=time.time(), sent_count=before.sent_count)     # the next try still waits
    else:
        meta.lost = replace(meta.lost, sent_at=time.time())       # the time it has to show in counts from here
    save_sessions_meta()
    logger.info("lost resume: session=%s stop=%s sent=%s sent_count=%d", meta.id, before.stop, stage.value,
                meta.lost.sent_count)
    return stage


async def _send_now(meta: SessionDef, rows: list[dict], hold_rules: dict[str, HoldRule]) -> None:
    """Tell a tab whose claude runs, once it is still to be told when read again inside the claim."""
    with claimed(meta.id) as mine:
        if not mine or meta.lost is None:
            return
        _, answer = await _read(meta, meta.lost, await _pane_of(meta.id), first=False, rows=rows,
                                hold_rules=hold_rules)
        if answer == SEND:
            await _send(meta)


async def _wake_and_send(meta: SessionDef, rows: list[dict], hold_rules: dict[str, HoldRule]) -> bool:
    """Start the claude of a marked tab and tell it. → whether its claude is up (= its children may start)."""
    if not await move_before_reopening(meta.id, with_shell=True):       # before the claim: the move claims the tab
        logger.info("lost resume: the tab is not on the account to reopen it on; next look session=%s", meta.id)
        return False
    with claimed(meta.id) as mine:
        if not mine or meta.lost is None:
            return False
        tab, answer = await _read(meta, meta.lost, await _pane_of(meta.id), first=False, rows=rows,
                                  hold_rules=hold_rules)
        # a move opens the tab itself: the message waits for that launch
        if answer in (WAKE, SEND) or answer == WAIT and tab.claude == STARTING and not tab.gated:
            return await _send(meta) not in (None, Stage.GATED, Stage.NOT_TYPED)
    return tab.claude == PRESENT


def _send_aside(session_id: str, work: Coroutine[object, object, None]) -> None:
    """Tell a running tab without holding the look: a tab may take long to take a message."""
    task = asyncio.create_task(work)
    _sending[session_id] = task

    def _done(finished: asyncio.Task) -> None:
        _sending.pop(session_id, None)
        if not finished.cancelled() and finished.exception() is not None:
            logger.error("lost resume: telling session=%s failed", session_id, exc_info=finished.exception())

    task.add_done_callback(_done)


async def tick(*, first: bool = False) -> dict[str, str]:
    """Look over every tab once; `first` only finds. It does not wait for the starts and the messages it begins.
    → what was answered for the tabs acted on."""
    _wakes.stop_filling()
    rows = await asyncio.to_thread(read_all_rate_limits_tail)
    hold_rules = read_hold_rules()
    session_ids = list(sessions_meta)
    panes = await asyncio.to_thread(lost_sensors.panes_of, session_ids)
    acted: dict[str, str] = {}
    waiting: list[Waking] = []
    parents_to_come: set[str] = set()
    for session_id in session_ids:
        meta = sessions_meta.get(session_id)
        if meta is None or _wakes.holds(session_id) or session_id in _sending:
            continue
        try:
            mark = meta.lost
            if mark is None:
                _wakes.forget(session_id)
                found = await _find(meta, panes.get(session_id), time.time())
                if found == START_NEW:
                    _note_try(meta, time.time())
                    _wakes.start(session_id, _start_new(meta))
                elif found == GIVE_UP_NEW:
                    await _give_up_new(meta)
                if found is not None:
                    acted[session_id] = found
                continue
            tab, answer = await _read(meta, mark, panes.get(session_id), first=first, rows=rows,
                                      hold_rules=hold_rules)
            # a parent that waits for its account, or was given up on, does not hold its children back
            if tab.claude != PRESENT and not tab.gated and answer in (WAKE, WAIT):
                parents_to_come.add(session_id)
            if answer == DELIVERED:
                _settle(meta)
            elif answer == DROP:
                _drop(meta, mark)
            elif answer == GIVE_UP:
                await _give_up(meta, tab.facts.last_row_at)
            elif answer == SEND:
                _send_aside(session_id, _send_now(meta, rows, hold_rules))
            elif answer == WAKE:
                waiting.append(Waking(session_id, meta.parent_id if meta.child else None, mark.stopped_at))
            if answer != WAIT:
                acted[session_id] = answer
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("lost resume: look at %s failed", session_id)

    def _start_of(session_id: str) -> Coroutine[object, object, bool] | None:
        meta = sessions_meta.get(session_id)
        # read again: the tab may have been put to sleep by hand or stopped at a line while it stood in the line
        if meta is None or meta.lost is None or meta.held_at is not None:
            return None
        return _wake_and_send(meta, rows, hold_rules)

    _wakes.offer(tuple(waiting), parents_to_come, _start_of)
    return acted


async def resume_loop(interval_sec: float = TICK_SEC) -> None:
    """Look over the tabs at once, finding only, and then every `interval_sec` (= the rollover's interval)."""
    if os.environ.get("CPC_E2E") == "1":     # no claude runs in a test of the screens: every tab would read as cut off
        return
    logger.info("lost resume loop started (interval=%ds)", interval_sec)
    first = True
    try:
        while True:
            try:
                await tick(first=first)
                first = False
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("lost resume loop iteration failed")
            await asyncio.sleep(interval_sec)
    except asyncio.CancelledError:
        _wakes.cancel()
        for task in list(_sending.values()):
            task.cancel()
        logger.info("lost resume loop cancelled")
        raise
