"""Stops the claude of a tab and makes sure it is gone before anything starts in its place.

The claude is ended first and the tab's tmux session is removed after it is gone. A claude that stays is still seen
in its pane, so nothing starts a second one beside it and the next try finds the same process. The session is seen to
be gone before the stop is called done: one that stayed would take the next launch in the environment it was made
with. A pane that cannot be read is read again a few times before the stop gives up, and the answer says which of the
two kept it from stopping (`stop_result.py`). Called by the session routes (restart, account move, delete).
"""

from __future__ import annotations

import asyncio
import logging
import time

import psutil

from backend.terminal.pty_discover import LOOK_AGAIN_SEC, PANE_LOOKS, ClaudeLook, look_for_claude
from backend.terminal.runner import is_tmux_session_gone, kill_tmux_session
from backend.terminal.stop_result import StopResult

logger = logging.getLogger(__name__)

#: How long a claude asked to end gets to end on its own before it is killed
STOP_WAIT_SEC = 5.0
#: How long a killed claude gets to disappear from the process table
KILL_WAIT_SEC = 2.0
#: How long the tab's session is removed again while it is not seen to be gone, and how often it is looked at (tmux
#: gives no answer within its limit on a loaded machine)
GONE_WAIT_SEC = 20.0
GONE_LOOK_SEC = 0.5


def _wait_gone(process: psutil.Process, timeout_sec: float) -> bool:
    """True once `process` has ended (= waits at most `timeout_sec`)."""
    gone, _alive = psutil.wait_procs([process], timeout=timeout_sec)
    return bool(gone)


def stop_claude(session_id: str) -> StopResult:
    """End the claude in a tab's pane (SIGTERM, then a kill when it outlives `STOP_WAIT_SEC`) and then remove the
    tab's tmux session. `NOT_STOPPED` when that claude is still running (the tmux session is then left as it was) and
    when the session could not be seen to be gone; `PANE_UNKNOWN` when what the pane runs stayed unknown (nothing is
    touched then). Blocks; callers on the event loop use `stop_tab`."""
    look = _look_until_known(session_id)
    if not look.is_known:
        logger.warning("what the pane of session=%s runs is not known; nothing is stopped", session_id)
        return StopResult.PANE_UNKNOWN
    if look.pid is not None and not _end_claude(session_id, look.pid):
        return StopResult.NOT_STOPPED
    return StopResult.STOPPED if _remove_session(session_id) else StopResult.NOT_STOPPED


def _look_until_known(session_id: str) -> ClaudeLook:
    """`look_for_claude`, asked up to `PANE_LOOKS` times while it is not known, as a send does: a stop given up costs
    a minute to whoever has no look of its own to make."""
    for looks_left in range(PANE_LOOKS - 1, -1, -1):
        look = look_for_claude(session_id)
        if look.is_known or not looks_left:
            break
        time.sleep(LOOK_AGAIN_SEC)
    return look


def _remove_session(session_id: str) -> bool:
    """Remove the tab's tmux session. True once tmux answers that there is none."""
    deadline = time.monotonic() + GONE_WAIT_SEC
    while True:
        kill_tmux_session(session_id)
        if is_tmux_session_gone(session_id):
            return True
        if time.monotonic() >= deadline:
            logger.error("the terminal of session=%s is still there, or tmux does not answer", session_id)
            return False
        time.sleep(GONE_LOOK_SEC)


def _end_claude(session_id: str, pid: int) -> bool:
    """True once the claude `pid` is gone."""
    try:
        process = psutil.Process(pid)
        process.terminate()
        if _wait_gone(process, STOP_WAIT_SEC):
            return True
        logger.warning("claude of session=%s pid=%s did not end when asked; killing it", session_id, pid)
        process.kill()
        if _wait_gone(process, KILL_WAIT_SEC):
            return True
    except psutil.NoSuchProcess:
        return True
    except psutil.AccessDenied:
        logger.error("claude of session=%s pid=%s may not be signalled", session_id, pid, exc_info=True)
        return False
    logger.error("claude of session=%s pid=%s is still running after a kill", session_id, pid)
    return False


async def stop_tab(session_id: str) -> StopResult:
    """`stop_claude` off the event loop."""
    return await asyncio.to_thread(stop_claude, session_id)
