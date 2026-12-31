"""Opens the tabs a move to another account left without a claude. The move marks the tab (`launch_owed`,
`accounts/account_move.py`) before it starts its terminal, and the claude's SessionStart takes the mark off; the typing
of the launch can fail, and then nothing else comes to the tab.

A look takes one marked tab that has no claude, nothing starting and no command running in its shell, and no request or
stop of the hold on it. It is put on the account it may run on, then sent the message to carry on when the client owes
it one, else only opened. A tab that could not be opened goes behind the others; after `OPEN_TRIES` its mark is taken
off and the next message to it opens it, as for any tab with no claude.

Used by `hold_patrol.py`, on the patrol's interval.
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import HTTPException

from backend._common.state import SessionDef, save_sessions_meta, sessions_meta
from backend.account_hold.hold_continue import continue_tab
from backend.account_hold.hold_mail import account_to_run_on
from backend.account_hold.hold_settings import HoldRule
from backend.account_hold.new_conversation_account import has_no_claude, move_before_reopen
from backend.terminal import input_ready
from backend.terminal.pty_discover import claude_pid_in_pane

logger = logging.getLogger(__name__)

# How many times a tab is tried before its mark is taken off.
OPEN_TRIES = 3

# The marked tabs, the one to try first first, and how many tries of each did not open it. Memory only.
_order: list[str] = []
_failed: dict[str, int] = {}
# The look under way: a tab can take as long to start as a launch is waited for, which the patrol does not wait for.
_looking: asyncio.Task | None = None


def _is_left_to_open(meta: SessionDef) -> bool:
    return (meta.launch_owed and meta.held_at is None and meta.pause_asked_at is None
            and meta.hold_asked_at is None)


def _has_claude(session_id: str) -> bool:
    """Whether a claude runs in the tab and is past its start, so that no launch is owed to it. Blocking."""
    return (input_ready.is_ready(session_id) and not input_ready.launching(session_id)
            and claude_pid_in_pane(session_id) is not None)


async def _open(session_id: str, rows: list[dict], hold_rules: dict[str, HoldRule], now: float) -> bool | None:
    """Open the tab's claude. → whether it has one (or one is on its way) now; None when nothing was tried, since no
    account is clear for the message it is owed."""
    # Imported here: the message route imports this package.
    from backend.routes.agent_messages import wake_tab  # noqa: PLC0415
    meta = sessions_meta[session_id]
    runs_on = None
    if meta.owes_carry_on and meta.lost is None:        # a cut-off tab is told by `lost_resume/`, once it is up
        runs_on = await asyncio.to_thread(account_to_run_on, meta, rows, hold_rules, now)
        if runs_on is None:
            return None
    if not await move_before_reopen(session_id):
        return False
    try:
        if runs_on is not None:
            await continue_tab(session_id, runs_on, stopped=False)
        else:
            await wake_tab(session_id)                     # opens it; nothing is typed to the claude
    except HTTPException as error:
        logger.warning("owed launch: the tab was not opened session=%s: %s", session_id, error.detail)
        return False
    return not (meta.launch_owed and await asyncio.to_thread(has_no_claude, session_id))


async def open_owed_launch(rows: list[dict], hold_rules: dict[str, HoldRule], now: float) -> str | None:
    """Open one marked tab that needs it. → the tab that was opened, None when none was."""
    marked = [session_id for session_id, meta in list(sessions_meta.items()) if meta.launch_owed]
    _order[:] = [session_id for session_id in _order if session_id in marked] + [
        session_id for session_id in marked if session_id not in _order]
    for gone in [session_id for session_id in _failed if session_id not in marked]:
        del _failed[gone]
    for session_id in list(_order):
        meta = sessions_meta.get(session_id)
        if meta is None or not _is_left_to_open(meta):
            continue
        input_ready.drop_expired_launch(session_id)
        if not await asyncio.to_thread(has_no_claude, session_id):
            if await asyncio.to_thread(_has_claude, session_id):
                meta.launch_owed = False                 # or an `/exit` of that claude would be taken back later
                save_sessions_meta()
            continue
        opened = await _open(session_id, rows, hold_rules, now)
        if opened is None:
            continue
        _order.remove(session_id)
        if opened:
            _failed.pop(session_id, None)
            logger.info("owed launch: opened session=%s", session_id)
            return session_id
        _order.append(session_id)
        _failed[session_id] = _failed.get(session_id, 0) + 1
        if _failed[session_id] >= OPEN_TRIES:
            meta.launch_owed = False
            save_sessions_meta()
            del _failed[session_id]
            logger.warning("owed launch: gave up session=%s tries=%d; the next message to it opens it", session_id,
                           OPEN_TRIES)
        return None                                      # one tab in a look
    return None


async def _open_and_log(rows: list[dict], hold_rules: dict[str, HoldRule], now: float) -> None:
    """`open_owed_launch` as a task nobody waits for: what it raises is logged, not lost with the task."""
    try:
        await open_owed_launch(rows, hold_rules, now)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("owed launch: the look failed")


def start_opening(rows: list[dict], hold_rules: dict[str, HoldRule], now: float) -> asyncio.Task | None:
    """Start a look unless one is under way, without waiting for it. → its task, None when one was under way. Call it
    on the event loop."""
    global _looking
    if _looking is not None and not _looking.done() and _looking.get_loop() is asyncio.get_running_loop():
        return None
    _looking = asyncio.create_task(_open_and_log(rows, hold_rules, now))
    return _looking


def stop_opening() -> None:
    """Cancel the look under way (the backend stops)."""
    if _looking is not None and not _looking.done():
        _looking.cancel()
