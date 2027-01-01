"""The mark of a tab whose next conversation is to be a new one (`SessionDef.new_conversation`): written before the old
claude is ended, cleared once the next one is heard from, and, for a rollover whose opening was not typed, the way to
start that conversation later. While the mark is there a launcher's tab reopens nothing (`session_resolver.py`) and its
first message starts anew, with the mark's words first when it holds any (`first_message.py`).

Used by `routes/sessions.py` (the restart), `routes/rollover.py`, `routes/hooks.py`, and by a patrol that looks after
tabs whose claude is gone (`owed_first_message`, `start_owed_conversation`).
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from backend._common.new_conversation_mark import NewConversationMark
from backend._common.state import SessionDef, save_sessions_meta, sessions_meta
from backend.terminal import input_ready, pane_refusal
from backend.terminal.pty_discover import claude_in_pane
from backend.terminal.session_resolver import ensure_pty_session_for, uses_launcher
from backend.terminal.stop_result import StopResult

logger = logging.getLogger(__name__)

# The tabs whose old claude is being ended now: what is heard from a tab then is still the old conversation.
_ending: set[str] = set()


async def end_for_new_conversation(session_id: str, first_message: str | None,
                                   stop: Callable[[str], Awaitable[StopResult]]) -> StopResult:
    """Mark the tab for a new conversation (opening with `first_message`, when there is one), then end its claude with
    `stop`. The mark is saved first, so that a backend that stops in between keeps it; a claude that could not be ended
    puts back what was there. → what `stop` answered."""
    meta = sessions_meta.get(session_id)
    if meta is None:
        return await stop(session_id)
    before = meta.new_conversation
    meta.new_conversation = NewConversationMark(first_message)
    save_sessions_meta()
    _ending.add(session_id)
    try:
        stopped = await stop(session_id)
    finally:
        _ending.discard(session_id)
    if not stopped:
        meta.new_conversation = before
        save_sessions_meta()
    return stopped


def note_claude_heard(session_id: str) -> None:
    """A claude of the tab announced itself or took a prompt: the conversation that was asked for has begun (or, when the
    old claude was never ended, is not coming), so the mark goes. Ignored while the old claude is being ended."""
    meta = sessions_meta.get(session_id)
    if meta is None or meta.new_conversation is None or session_id in _ending:
        return
    meta.new_conversation = None
    save_sessions_meta()
    logger.info("new conversation: begun session=%s", session_id)


def opening_of(session_id: str) -> str | None:
    """The words the tab's new conversation is still to open with, None when none are owed."""
    meta = sessions_meta.get(session_id)
    return meta.new_conversation.first_message if meta is not None and meta.new_conversation is not None else None


def owed_first_message(meta: SessionDef) -> bool:
    """Whether the tab's new conversation is still to be opened with words the record keeps (a rollover's)."""
    return meta.new_conversation is not None and meta.new_conversation.first_message is not None


async def start_owed_conversation(session_id: str) -> bool:
    """Start the tab's new conversation with the words it is owed, for a tab whose claude is gone. Nothing is started
    while the old claude is being ended, a launch is under way or a claude runs, and the same words sent again while the
    launch is in flight are not typed twice. A pane that cannot be read is noted (`pane_refusal.py`). The caller decides
    whether the tab's account may run now. → True when the words are on their way."""
    if session_id in _ending or opening_of(session_id) is None:
        return False
    if not input_ready.is_ready(session_id) or input_ready.launching(session_id):
        return False
    runs = await asyncio.to_thread(claude_in_pane, session_id)
    if runs is not False:       # also when that is not known
        if runs is None:
            pane_refusal.note(session_id)
        return False
    if not uses_launcher(session_id):
        # this agent's claude is started by itself; without one the words would be typed into a shell
        await ensure_pty_session_for(session_id)
        if not input_ready.launching(session_id):
            runs = await asyncio.to_thread(claude_in_pane, session_id)
            if not runs:
                if runs is None:
                    pane_refusal.note(session_id)
                return False
    text = opening_of(session_id)       # read again: the tab may have been heard from, restarted or closed
    if text is None:
        return False
    from backend.terminal.routes import pty_send  # noqa: PLC0415  (= the routes read this module's callers)
    result = await pty_send(session_id, {"text": text, "enter": True}, None)
    logger.info("new conversation: started with the owed words session=%s ok=%s", session_id, result.get("ok"))
    return bool(result.get("ok"))
