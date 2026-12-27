"""The one wake of each tab. Whatever asks for a tab to be woken (a send, the screen's `/wake`, a voice call, another
tab's message, Deck, an ask, a notice of the client) starts the wake here or joins the one that runs, so that a tab is
never woken twice at once. A wake runs on whether or not anyone still waits for it, and it ends at a stop of the backend.

The work of a wake belongs to a layer above the terminal (`routes/agent_messages.py`) and is registered when the backend
starts (`register`), as is the question whether a tab is being put to sleep. With nothing registered the terminal's send
keeps no message back for a wake.

While the wake of a tab runs it is `waking`; when it ends in an error it is `failed` (the reason is in the log, and the
next try starts it again). The overview reads that (`state_of`, key `wake`) and is told at each change. Used by
`terminal/first_message.py`, `terminal/routes.py`, `terminal/receipt.py`, `routes/agent_messages.py`,
`routes/hooks.py`, `routes/overview.py` and `main.py`.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from backend._common.state import sessions_meta, sessions_overview
from backend._internal.stop_signal import BackendStopping, until_stop
from backend.terminal import input_ready
from backend.terminal.pty_discover import claude_in_pane

logger = logging.getLogger(__name__)

WAKING = "waking"
FAILED = "failed"

_Work = Callable[[str], Awaitable[bool]]

# The work of a wake and the look for a tab that is being put to sleep, as registered at the start.
_work: _Work | None = None
_is_falling_asleep: Callable[[str], bool] = lambda _tab_id: False
# The wake of each tab that has one running, the tabs whose last wake failed, and who is told of a failure.
_wakes: dict[str, asyncio.Task[bool]] = {}
_failed: set[str] = set()
_failure_listeners: list[Callable[[str], None]] = []


def register(work: _Work | None, *, is_falling_asleep: Callable[[str], bool] | None = None) -> None:
    """Set the coroutine function that wakes a tab, and what says whether a tab is being put to sleep (None clears
    both)."""
    global _work, _is_falling_asleep
    _work = work
    _is_falling_asleep = is_falling_asleep or (lambda _tab_id: False)


def on_failure(listener: Callable[[str], None]) -> None:
    """Call `listener` with the tab's id when a wake of a tab fails, before anything that waits for the wake goes on."""
    _failure_listeners.append(listener)


def start(tab_id: str, work: _Work | None = None) -> asyncio.Task[bool]:
    """The wake of the tab: the one that runs, or a new one that does `work` (default: the registered one). Called from
    the event loop; it returns at once. The task answers what `work` answers and raises what it raises."""
    running_wake = running(tab_id)
    if running_wake is not None:
        return running_wake
    work = work or _work
    if work is None:
        raise RuntimeError("no wake is registered")
    _failed.discard(tab_id)
    task = asyncio.get_running_loop().create_task(_run(tab_id, work))
    _wakes[tab_id] = task
    task.add_done_callback(lambda done: _forget(tab_id, done))
    sessions_overview.notify()
    return task


def running(tab_id: str) -> asyncio.Task[bool] | None:
    """The wake of the tab that has not ended yet, else None."""
    task = _wakes.get(tab_id)
    return task if task is not None and not task.done() else None


async def must_wake_before_typing(tab_id: str) -> bool:
    """Whether a message for the tab has to wait for a wake: one runs, or the tab sleeps and either is still being put to
    sleep or has no claude in its terminal. False when no wake is registered."""
    if _work is None:
        return False
    if running(tab_id) is not None:
        return True
    meta = sessions_meta.get(tab_id)
    if meta is None or meta.sleep is None:
        return False
    return _is_falling_asleep(tab_id) or not await asyncio.to_thread(claude_in_pane, tab_id)


def state_of(tab_id: str) -> str | None:
    """`waking` while a wake runs, or while the launch of a sleeping tab is on its way (the terminal's screen or a move
    between accounts typed it); `failed` when the last wake failed; else None."""
    if running(tab_id) is not None:
        return WAKING
    meta = sessions_meta.get(tab_id)
    if meta is not None and meta.sleep is not None and input_ready.launching(tab_id):
        return WAKING
    return FAILED if tab_id in _failed else None


def clear_failure(tab_id: str) -> None:
    """Forget that the last wake of the tab failed (its claude started after all)."""
    _failed.discard(tab_id)


async def _run(tab_id: str, work: _Work) -> bool:
    try:
        return await until_stop(work(tab_id))
    except BackendStopping:
        raise
    except Exception:
        logger.exception("tab not woken tab=%s", tab_id)
        _failed.add(tab_id)
        for listener in _failure_listeners:
            listener(tab_id)
        raise
    finally:
        sessions_overview.notify()


def _forget(tab_id: str, done: asyncio.Task[bool]) -> None:
    if _wakes.get(tab_id) is done:
        del _wakes[tab_id]
    if not done.cancelled():
        done.exception()        # read here: nobody may be waiting, and the failure is logged already


def forget_all() -> None:
    """Forget every state and stop the wakes that run (for the tests, which share this module's state)."""
    for task in list(_wakes.values()):
        try:
            task.cancel()
        except RuntimeError:  # benign: the loop of the task is closed already, so there is nothing left to stop
            pass
    _wakes.clear()
    _failed.clear()
