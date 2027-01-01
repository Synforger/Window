"""Moves the tabs a switch of whole agents marked (`moves_now`), without waiting for a break: a tab that is answering is
stopped and carries on on the other account. The move is the one the other features use (`account_move.py`), with the
conversation cut through the tool results of the turn under way, no pin, and one message to carry on for a tab that was
in the middle of something, followed by the texts that were still in the queue of the claude that was stopped. A tab
with no claude and a conversation to reopen is left to move when it is reopened; a tab with nothing to carry over only
has its account written.

`SLOTS` tabs are opened at a time; a slot is given up `SLOT_HOLD_SEC` after its claude was started, announced or not. A
tab another feature holds, or whose terminal cannot be read, is tried again every `RETRY_SEC`, for `GIVE_UP_SEC` at
most; then its mark is taken off and the account fallback's patrol moves it at its next break. A claude that has not
announced itself `STARTUP_SEC` after its start is reported as stopped at its start (a window of Claude Code's own waits
there); nothing is typed into it. Such a tab can still be switched again: it is moved from the record it names. The tab
that asked for the switch is moved last.

A switch that finds a tab still in the hand of the move before it waits for that move to let go, marks the tab again and
moves it to where the table then has it. The move waited for neither counts the tab nor tells it anything.

The marks are stored with the tabs, so a backend that starts again goes on with them (`resume_moves`). The progress is
kept in memory only: a switch pressed while one is still under way adds to it.

Used by `routes/settings.py` (start, progress) and `main.py` (resume, stop).
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Collection, Coroutine
from dataclasses import dataclass, field
from enum import Enum

from fastapi import HTTPException

from backend._common.state import SessionDef, save_sessions_meta, sessions_meta, sessions_overview
from backend.accounts import account_move
from backend.accounts.tab_claim import claimed
from backend.accounts.tier_account_settings import read_table
from backend.accounts.tier_accounts import home_account, runs_elsewhere, write_home
from backend.fork.lineage import LineageCut
from backend.jsonl import jsonl_watcher
from backend.jsonl import resolver as jsonl_resolver
from backend.sleep.sleep_judgement import (
    AWAITING_TOOL_RESULT, CLAUDE_UNKNOWN, CRON_SCHEDULED, PERMISSION_OPEN, PROCESSES_RUNNING, TURN_OPEN,
    WAKEUP_SCHEDULED)
from backend.terminal.pty_discover import look_for_claude

logger = logging.getLogger(__name__)

#: How many tabs are opened at a time
SLOTS = 4
#: The wait before a tab that could not be moved is tried again, and how long it is tried
RETRY_SEC = 3.0
GIVE_UP_SEC = 600.0
#: A claude that has not announced itself this long after its start is stopped at its start: 90 % of starts on a loaded
#: machine took under 58.7 s, twice that
STARTUP_SEC = 120.0
#: How long a start holds its slot, and how often it is looked at
SLOT_HOLD_SEC = 60.0
STARTUP_LOOK_SEC = 1.0
#: The wait before the tab that asked is moved, so that the answer to its command lands in its conversation first
REQUESTER_GRACE_SEC = 5.0
#: The wait after a start of the backend, in which it finds the claudes that are running
RESUME_DELAY_SEC = 15.0

#: What a running tab was doing that its move cuts off, so that it is told to carry on
_MID_WORK = frozenset({TURN_OPEN, AWAITING_TOOL_RESULT, PROCESSES_RUNNING, PERMISSION_OPEN, WAKEUP_SCHEDULED,
                       CRON_SCHEDULED})
#: The refusals of a move that may pass by themselves
_PASSING_REFUSALS = frozenset({"tab_not_stopped", "cannot_fork_here"})


class _Outcome(Enum):
    DONE = "done"          # it is where it belongs, or will be when it is reopened
    STARTED = "started"    # moved, and a claude was started for it
    RETRY = "retry"        # not now
    FAILED = "failed"
    DROPPED = "dropped"    # no longer marked: something else wrote its account


@dataclass
class Progress:
    """How the switches under way stand, or the last ones done. `tabs` are the ones that were to move."""

    tabs: set[str] = field(default_factory=set)
    moved: set[str] = field(default_factory=set)
    failed: list[str] = field(default_factory=list)
    stuck: list[str] = field(default_factory=list)

    def expect(self, session_id: str) -> None:
        """Count the tab among the ones to move, with nothing said yet of how that went."""
        self.tabs.add(session_id)
        self.moved.discard(session_id)
        for ended in (self.failed, self.stuck):
            if session_id in ended:
                ended.remove(session_id)

    def to_dict(self) -> dict:
        """The progress as the screen shows it. A tab that was stopped at its start and has announced itself since
        counts as moved."""
        stuck = [sid for sid in self.stuck if sid in sessions_meta and sessions_meta[sid].launch_owed]
        moved = len(self.moved) + len(self.stuck) - len(stuck)

        def named(ids: list[str]) -> list[dict[str, str]]:
            return [{"id": sid, "title": sessions_meta[sid].title} for sid in ids if sid in sessions_meta]
        return {"total": len(self.tabs), "moved": moved, "failed": named(self.failed), "stuck": named(stuck),
                "done": moved + len(self.failed) + len(stuck) >= len(self.tabs)}


_progress: Progress | None = None
# The tabs whose claude was stopped at its start after a move, and has not been heard from since
_stuck: set[str] = set()
# The tabs being moved now, the ones of them a later switch waits to move again, and the tasks under way (a task nobody
# holds may be dropped before it ends).
_in_hand: set[str] = set()
_waiting: set[str] = set()
_tasks: set[asyncio.Task] = set()
_slots: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None


def progress() -> dict | None:
    """How the last switch stands, None when there was none since the backend started."""
    return None if _progress is None else _progress.to_dict()


def _spawn(work: Coroutine) -> asyncio.Task:
    task = asyncio.create_task(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


def _slot() -> asyncio.Semaphore:
    global _slots
    loop = asyncio.get_running_loop()
    if _slots is None or _slots[0] is not loop:
        _slots = (loop, asyncio.Semaphore(SLOTS))
    return _slots[1]


def start_moves(session_ids: list[str], *, requester: str | None = None, sleeping: Collection[str] = ()) -> None:
    """Move the marked tabs `session_ids`, `requester` last, without waiting. `sleeping` are the tabs of the switch that
    need no move now (they move when woken). Call it on the event loop."""
    global _progress
    if _progress is None or _progress.to_dict()["done"]:
        _progress = Progress()
    for session_id in (*session_ids, *sleeping):
        _progress.expect(session_id)
    _progress.moved.update(sleeping)
    _spawn(_move_all(session_ids, requester))


def resume_moves() -> None:
    """Go on with the moves a backend before this one left. Call it on the event loop."""
    left = [session_id for session_id, meta in list(sessions_meta.items()) if meta.moves_now]
    if left:
        logger.info("agent switch: going on with the moves left tabs=%d", len(left))
        _spawn(_resume(left))


async def _resume(session_ids: list[str]) -> None:
    await asyncio.sleep(RESUME_DELAY_SEC)
    start_moves(session_ids)


def stop_moves() -> None:
    """Cancel the moves under way (the backend stops); their marks stay."""
    for task in list(_tasks):
        task.cancel()


async def _move_all(session_ids: list[str], requester: str | None) -> None:
    await asyncio.gather(*(_move_tab(session_id) for session_id in session_ids if session_id != requester))
    if requester in session_ids:
        await asyncio.sleep(REQUESTER_GRACE_SEC)
        await _move_tab(requester)


async def _move_tab(session_id: str) -> None:
    """Move one marked tab, once the move before this one has let go of it, and watch its claude start."""
    waited = session_id in _in_hand
    if waited:
        if session_id in _waiting:
            return                          # one waits already: it reads where the tab belongs when it moves it
        _waiting.add(session_id)
        try:
            while session_id in _in_hand:
                await asyncio.sleep(STARTUP_LOOK_SEC)
        finally:
            _waiting.discard(session_id)
    _in_hand.add(session_id)
    try:
        outcome, mid_work, started = await _try_move(session_id)
        if outcome is _Outcome.STARTED:
            if session_id in _waiting:
                _mark_again(session_id)     # the move took the mark of the later switch off
            if started:
                await _arrived(session_id, mid_work)
            else:
                _spawn(_watch(session_id, mid_work))
            return
    except Exception:
        logger.exception("agent switch: the move of a tab failed session=%s", session_id)
        outcome = _Outcome.FAILED
    if _let_go(session_id):
        return
    _finish(session_id, outcome)
    if waited and outcome is not _Outcome.FAILED:
        await _tell(session_id, mid_work=False)     # the move waited for left what it owes the tab to this one


async def _try_move(session_id: str) -> tuple[_Outcome, bool, bool]:
    """Try the move until it no longer only may pass. → what came of it, whether the tab was cut off in the middle of
    something, and whether a claude started for it announced itself while it held its slot."""
    loop = asyncio.get_running_loop()
    began = loop.time()
    while True:
        async with _slot():
            outcome, mid_work = await _attempt(session_id, waited_sec=loop.time() - began)
            started = outcome is _Outcome.STARTED and await _wait_started(session_id, SLOT_HOLD_SEC)
        if outcome is not _Outcome.RETRY:
            return outcome, mid_work, started
        if loop.time() >= began + GIVE_UP_SEC:
            logger.warning("agent switch: gave up on a tab, it moves at its next break session=%s", session_id)
            return _Outcome.FAILED, mid_work, False
        await asyncio.sleep(RETRY_SEC)


def _mark_again(session_id: str) -> None:
    meta = sessions_meta.get(session_id)
    if meta is not None:
        meta.moves_now = True
        save_sessions_meta()


def _let_go(session_id: str) -> bool:
    """The move of the tab is over. → whether a later switch waits for it: the tab is then marked for that one, and what
    came of this move is neither counted nor told."""
    _in_hand.discard(session_id)
    if session_id not in _waiting:
        return False
    _mark_again(session_id)
    return True


def _finish(session_id: str, outcome: _Outcome) -> None:
    """Take the mark off a tab that is not moved further, and count it."""
    meta = sessions_meta.get(session_id)
    if meta is not None and meta.moves_now:
        meta.moves_now = False
        save_sessions_meta()
        sessions_overview.notify()
    if _progress is None:
        return
    if outcome is _Outcome.FAILED:
        _progress.failed.append(session_id)
    else:
        _progress.moved.add(session_id)


async def _wait_started(session_id: str, wait_sec: float) -> bool:
    """Whether the claude started for the move announced itself within `wait_sec` (a tab that was closed counts)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_sec
    while (meta := sessions_meta.get(session_id)) is not None and meta.launch_owed:
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(STARTUP_LOOK_SEC)
    return True


async def _watch(session_id: str, mid_work: bool) -> None:
    """Go on watching a start that has given up its slot."""
    try:
        if await _wait_started(session_id, STARTUP_SEC - SLOT_HOLD_SEC):
            await _arrived(session_id, mid_work)
            return
        logger.warning("agent switch: a claude has not announced itself session=%s waited_sec=%d", session_id,
                       STARTUP_SEC)
        _stuck.add(session_id)
        if not _let_go(session_id) and _progress is not None:
            _progress.stuck.append(session_id)
    except Exception:
        logger.exception("agent switch: watching a start failed session=%s", session_id)
        _let_go(session_id)


async def _arrived(session_id: str, mid_work: bool) -> None:
    """A moved tab's claude is up: count it, and tell it what the move owes it."""
    _stuck.discard(session_id)
    if _let_go(session_id):
        return
    if _progress is not None:
        _progress.moved.add(session_id)
    await _tell(session_id, mid_work=mid_work)


async def _tell(session_id: str, *, mid_work: bool) -> None:
    """Tell a tab whose claude is up to carry on, when it was in the middle of something, and then hand over what is kept
    for it. A message it does not take stays owed and the account hold's patrol sends it."""
    meta = sessions_meta.get(session_id)
    if meta is None or meta.launch_owed or not (mid_work or meta.owes_carry_on):
        return
    # Imported here: the account hold imports this package.
    from backend.account_hold.hold_continue import continue_tab  # noqa: PLC0415
    from backend.account_hold.hold_resume import lock_of, start_delivering  # noqa: PLC0415
    async with lock_of(session_id):        # what is kept for the tab is typed after the message to carry on
        await continue_tab(session_id, meta.account_id, stopped=False)
    if meta.kept_messages:
        start_delivering(session_id)


async def _attempt(session_id: str, *, waited_sec: float) -> tuple[_Outcome, bool]:
    """Try to move one tab now. → what came of it, and whether the tab was cut off in the middle of something."""
    meta = sessions_meta.get(session_id)
    if meta is None or not meta.moves_now:
        return _Outcome.DROPPED, False
    if meta.account_pinned:
        return _Outcome.DONE, False
    if not write_home(meta, read_table()):
        return _Outcome.RETRY, False
    target = home_account(meta)
    if meta.sleep is not None or target is None or not runs_elsewhere(meta, target):
        return _Outcome.DONE, False
    with claimed(session_id) as mine:
        if not mine:
            return _Outcome.RETRY, False
        try:
            stopped_at_start = session_id in _stuck or waited_sec >= STARTUP_SEC
            return await _move_claimed(session_id, meta, target, stopped_at_start=stopped_at_start)
        except HTTPException as error:
            code = error.detail.get("code") if isinstance(error.detail, dict) else None
            if code in _PASSING_REFUSALS:
                return _Outcome.RETRY, False
            logger.warning("agent switch: could not move session=%s to=%s: %s", session_id, target, error.detail)
            return _Outcome.FAILED, False


async def _move_claimed(session_id: str, meta: SessionDef, target: str, *,
                        stopped_at_start: bool) -> tuple[_Outcome, bool]:
    """The move itself, under the tab's claim. `stopped_at_start` says a claude that has not announced itself is not
    waited for any more."""
    # Imported here: both import this package.
    from backend.account_fallback.fallback_sensors import read_tab_break  # noqa: PLC0415
    from backend.account_hold.new_conversation_account import shell_runs_command  # noqa: PLC0415
    look = await asyncio.to_thread(look_for_claude, session_id)
    if not look.is_known:
        return _Outcome.RETRY, False
    if look.pid is None:
        if await asyncio.to_thread(shell_runs_command, session_id):
            return _Outcome.RETRY, False                           # a start, or a command, is on its way
        if await asyncio.to_thread(account_move.has_record_to_open, session_id):
            return _Outcome.DONE, False                            # moved when it is reopened (`moves_at_break`)
        await account_move.write_account_of_empty_tab(session_id, target, fallback_from=None)
        return _Outcome.DONE, False
    live = jsonl_resolver.resolve_jsonl(session_id, prefer="live")
    if live is None or not live.is_file():
        announced = jsonl_watcher.announced_path(session_id)
        never_announced = announced is None and stopped_at_start
        if not never_announced and (announced is None or announced.is_file() or meta.task_owed):
            return _Outcome.RETRY, False                           # its conversation cannot be told yet
        if not (never_announced and await asyncio.to_thread(account_move.has_record_to_open, session_id)):
            await account_move.write_account_of_empty_tab(session_id, target, fallback_from=None)
            return _Outcome.DONE, False
    tab_break = await asyncio.to_thread(read_tab_break, session_id)
    if CLAUDE_UNKNOWN in tab_break.blocked_by:
        return _Outcome.RETRY, False
    mid_work = meta.held_at is None and bool(
        _MID_WORK.intersection(tab_break.blocked_by) or tab_break.stop or tab_break.owed
        or meta.owes_carry_on or meta.pause_asked_at is not None)
    await account_move.move_tab_account(session_id, target, cut=LineageCut.THROUGH_TOOL_RESULTS, carries_on=mid_work,
                                        keeps_queued=True)
    meta.pause_asked_at = None                                     # a request for a break is moot once it moved
    save_sessions_meta()
    return _Outcome.STARTED, mid_work
