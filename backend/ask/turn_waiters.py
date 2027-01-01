"""The waits of the asks in flight: one per tab, ended by that tab's hooks.

`ask_turn.ask` starts a wait before it types into the tab; the `Stop` hook hands over the turn's last answer and the
`SessionStart` hook says a conversation has opened (= after `/clear`, `/resume` or `/branch`; `routes/hooks.py` calls
in here). A hook of a tab with no ask in flight changes nothing.

A stop of the backend ends every wait (`end_waits`, called from the lifespan's stop signal): no hook reaches a backend
that stops, and the server cancels what still waits at its timeout. A move of the tab to another account that stops its
claude ends the tab's wait (`end_for_account_move`, called by `accounts/account_move.py`): that turn gets no `Stop`.

A caller that closes its connection (= it stopped waiting for the answer) ends its ask's wait too: `TurnWaiter.leave`
says so, and the ask stops the turn it typed (`ask_turn.py`).
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

from backend._common.within import within
from backend._internal.stop_signal import BackendStopping

_T = TypeVar("_T")


#: Why a wait was ended from outside (`TurnWaiter.stop_reason`)
BACKEND_STOPPING = "backend_stopping"
ACCOUNT_MOVE = "account_move"


class CallerLeft(Exception):
    """The program that asked closed its connection, before its question was typed."""


class TurnWaiter:
    """One ask's wait on its tab: the answer of the turn it typed (and the conversation it was in), and the
    conversations that opened while it waited (= each `SessionStart`, with the conversation's id when the hook had one)."""

    def __init__(self) -> None:
        self.answer: asyncio.Future[str] | None = None
        self.claude_session_id: str | None = None
        #: The size of the model's context window in tokens, as the turn's `Stop` hook says it (None: it did not)
        self.context_window: int | None = None
        self.openings: list[str | None] = []
        #: Set when the wait is ended from outside, and why (`stop_reason`)
        self.stopped = asyncio.Event()
        self.stop_reason = BACKEND_STOPPING
        #: Set when the caller closed its connection (= `leave`)
        self.left = asyncio.Event()
        #: Whether a `/resume` or `/branch` was typed and its conversation is awaited: its search stays on the screen
        #: until Escape closes it
        self.selection_open = False
        #: When the question was typed (= unix seconds; None before)
        self.typed_at: float | None = None
        self._opened = asyncio.Event()
        if _stopping:
            self.stopped.set()

    async def until_stop(self, work: Coroutine[Any, Any, _T]) -> _T:
        """Run `work` until it is over or the wait is ended from outside (`stopped`). → its result; at such an end it is
        cancelled, waited for to wind up (= a text being typed still gets its Enter) and `BackendStopping` is raised."""
        working = asyncio.ensure_future(work)
        stopping = asyncio.ensure_future(self.stopped.wait())
        try:
            await asyncio.wait({working, stopping}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stopping.cancel()
            if not working.done():
                working.cancel()
                await asyncio.wait({working})
        if working.cancelled():
            raise BackendStopping
        return working.result()

    async def until_left(self, work: Coroutine[Any, Any, _T]) -> _T:
        """Run `work` until it is over or the caller leaves. → its result; when the caller leaves it is cancelled, waited
        for to wind up and `CallerLeft` is raised."""
        working = asyncio.ensure_future(work)
        leaving = asyncio.ensure_future(self.left.wait())
        try:
            await asyncio.wait({working, leaving}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            leaving.cancel()
            if not working.done():
                working.cancel()
                await asyncio.wait({working})
        if working.cancelled():
            raise CallerLeft
        return working.result()

    def leave(self) -> None:
        """The caller closed its connection. Safe to call from anywhere (= it only sets an event)."""
        self.left.set()

    async def wait_opening(self, after: int, accept: Callable[[str | None], bool], timeout_sec: float) -> bool:
        """Wait for a conversation to open that `accept` takes (= it is given the id, or None when the hook sent none),
        among the openings after the first `after` ones. → whether one did within `timeout_sec`. `after` is
        `len(openings)` taken right before the typing that should open the conversation."""
        deadline = asyncio.get_running_loop().time() + timeout_sec
        while True:
            for opened in self.openings[after:]:
                if accept(opened):
                    return True
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return False
            self._opened.clear()
            try:
                await within(self._opened.wait(), remaining)
            except asyncio.TimeoutError:
                # benign: the time is up; the loop looks at the openings once more and answers False.
                pass

    def note_opening(self, claude_session_id: str | None) -> None:
        self.openings.append(claude_session_id)
        self._opened.set()


_waiters: dict[str, TurnWaiter] = {}
_stopping = False


def accept_waits() -> None:
    """The app started: asks wait until their turn is over."""
    global _stopping
    _stopping = False


def end_waits() -> None:
    """The process is stopping: every wait ends now, and one that starts later ends at once."""
    global _stopping
    _stopping = True
    for waiter in list(_waiters.values()):
        waiter.stopped.set()


def end_for_account_move(session_id: str) -> None:
    """The tab's claude was stopped for a move to another account: the wait on the tab ends now. A wait the backend's stop
    has ended keeps that reason."""
    waiter = _waiters.get(session_id)
    if waiter is not None and not waiter.stopped.is_set():
        waiter.stop_reason = ACCOUNT_MOVE
        waiter.stopped.set()


def is_stopping() -> bool:
    return _stopping


def start_waiting(session_id: str) -> TurnWaiter | None:
    """A new wait on the tab. → None when another ask already waits on it (= one ask at a time per tab)."""
    if session_id in _waiters:
        return None
    waiter = TurnWaiter()
    _waiters[session_id] = waiter
    return waiter


def waiter_of(session_id: str) -> TurnWaiter | None:
    """The wait of the ask in flight on the tab, or None when none is."""
    return _waiters.get(session_id)


def expect_answer(waiter: TurnWaiter) -> asyncio.Future[str]:
    """Take the next turn's answer from here on. Set right before the ask's text is typed, so that nothing typed
    before it (= a `/clear`) can be taken for the answer."""
    waiter.answer = asyncio.get_running_loop().create_future()
    return waiter.answer


def stop_waiting(session_id: str, waiter: TurnWaiter) -> None:
    """End the wait (= the ask answered, failed or gave up)."""
    if _waiters.get(session_id) is waiter:
        del _waiters[session_id]


def turn_ended(session_id: str, text: str, claude_session_id: str | None = None,
               context_window: int | None = None) -> None:
    """The tab's turn ended with `text` as its last answer (= the `Stop` hook). `claude_session_id` is the id of the
    Claude Code conversation the turn was in (= the hook's `session_id`), kept on the wait for the ask to hand on,
    and so is `context_window` (= the hook's size of the model's context window)."""
    waiter = _waiters.get(session_id)
    if waiter is not None and waiter.answer is not None and not waiter.answer.done():
        waiter.claude_session_id = claude_session_id
        waiter.context_window = context_window
        waiter.answer.set_result(text)


def conversation_opened(session_id: str, claude_session_id: str | None = None) -> None:
    """A conversation opened in the tab (= the `SessionStart` hook: also after `/clear`, `/resume` and `/branch`).
    `claude_session_id` is the opened conversation's id (= the hook's `session_id`)."""
    waiter = _waiters.get(session_id)
    if waiter is not None:
        waiter.note_opening(claude_session_id)
