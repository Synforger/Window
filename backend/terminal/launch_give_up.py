"""The one line the error log gets when the client stops waiting for a claude it was starting.

`input_ready.note_give_up` calls it for every such wait. The line says which wait gave up, what kind of launch had
been typed and what the tab's pane held, so that the next tab that does not start can be explained. Nothing of the
pane's screen is copied: it may show the conversation.
"""
from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)

_writing: set[asyncio.Task] = set()


def write_later(session_id: str, *, wait: str, waited_sec: float, typed: str) -> None:
    """Look at the tab's pane and write the line, beside the caller: what the caller does next does not wait for it."""
    task = asyncio.get_running_loop().create_task(_write(session_id, wait, waited_sec, typed))
    _writing.add(task)
    task.add_done_callback(_writing.discard)


async def written() -> None:
    """Wait for the lines still being written (= a test reads the log after it)."""
    if _writing:
        await asyncio.gather(*_writing)


async def _write(session_id: str, wait: str, waited_sec: float, typed: str) -> None:
    try:
        pane, claude = await asyncio.to_thread(_look, session_id)
    except Exception:
        logger.debug("the pane of a given up launch could not be looked at session=%s", session_id, exc_info=True)
        pane = claude = "unknown"
    logger.warning("gave up waiting for claude: session=%s wait=%s waited=%.0fs typed=%s pane=%s claude=%s",
                   session_id, wait, waited_sec, typed, pane, claude)


def _look(session_id: str) -> tuple[str, str]:
    """Whether the tab has a pane and whether a claude runs in it. Blocks on tmux and the process table."""
    # pty_discover reads input_ready, which calls this module.
    from backend.terminal.pty_discover import scan_panes  # noqa: PLC0415
    state = scan_panes([session_id])[session_id]
    return "yes" if state.has_session else "no", "yes" if state.runs_claude else "no"
