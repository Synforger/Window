"""Runs the looks of a patrol at its tabs side by side: a few at once, one at a time for a tab. A round starts them and
may leave them running; a tab whose earlier look is running is skipped by the next round, so one tab that is waited on
holds no other back.

A look runs on a place to read. Before it moves its tab it takes a place to move instead, of which there are as many
again, so that moves, which take long, hold up no reading. When all of those are taken it ends, and is run again from
the start once one is its own.

Used by `fallback_patrol.py`.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any

logger = logging.getLogger(__name__)

# A look: given whether it counts, it looks at its tab and says whether it moved it.
Look = Callable[[bool], Coroutine[Any, Any, bool]]


class TabLooks:
    """The looks under way, at most `limit` of them on places to read and `move_limit` (`limit` when not given) on
    places to move. A look is given whether it counts (the caller's word for a look on its interval) when it runs."""

    def __init__(self, limit: int, move_limit: int | None = None) -> None:
        self._limit = limit
        self._move_limit = limit if move_limit is None else move_limit
        self._tasks: dict[str, asyncio.Task[bool]] = {}
        # What the look of a tab that waits for a place is to run, and whether it counts.
        self._waiting: dict[str, tuple[Look, bool]] = {}
        # A semaphore belongs to the loop it was first waited on in, so they are made again for another loop: the
        # places to read, then the places to move.
        self._places: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore, asyncio.Semaphore] | None = None
        # The place each running look holds, the kind of place it asked to be run again on, and the looks so run.
        self._held: dict[str, asyncio.Semaphore] = {}
        self._asked: dict[str, asyncio.Semaphore] = {}
        self._run_again: set[str] = set()

    def start(self, session_id: str, look: Look, *, counts: bool = True) -> asyncio.Task[bool] | None:
        """Start `look` for the tab, to run when a place is free. → its task, which gives False when the look raised;
        None when a look of the tab is still under way. One that still waits for a place then runs `look` in place of
        its own (what that was made with is older by now), and counts if either did. Call it on the event loop."""
        loop = asyncio.get_running_loop()
        earlier = self._tasks.get(session_id)
        if earlier is not None and not earlier.done() and earlier.get_loop() is loop:
            if session_id in self._waiting:
                self._waiting[session_id] = (look, counts or self._waiting[session_id][1])
            return None
        if self._places is None or self._places[0] is not loop:
            self._places = (loop, asyncio.Semaphore(self._limit), asyncio.Semaphore(self._move_limit))
        self._waiting[session_id] = (look, counts)
        task = loop.create_task(self._run(session_id, self._places[1]))
        self._tasks[session_id] = task
        task.add_done_callback(lambda done: self._forget(session_id, done))
        return task

    def is_running(self, session_id: str) -> bool:
        """Whether a look of the tab has begun and not ended: one started now would be left out. A look that still waits
        for its first place is not running, as it takes the newer one in."""
        task = self._tasks.get(session_id)
        return task is not None and not task.done() and session_id not in self._waiting

    def is_run_again(self, session_id: str) -> bool:
        """Whether the running look of the tab has waited for a place since it began, so that what it was given may be
        old by now."""
        return session_id in self._run_again

    async def take_move_place(self, session_id: str) -> bool:
        """From the look of the tab, before it moves the tab: give its place to read back for a place to move. True when
        it has one (= move now). False when all are taken: the look ends at once, changing nothing, and is run again
        once a place to move is its own."""
        _loop, reads, moves = self._places
        if self._held[session_id] is moves:
            return True
        if moves.locked():
            self._asked[session_id] = moves
            return False
        await moves.acquire()                   # one is free, so this does not wait: what the look holds stays with it
        reads.release()
        self._held[session_id] = moves
        return True

    def leave_move_place(self, session_id: str) -> bool:
        """From the look of the tab, when there is no move after all but more to do: True when it holds a place to move,
        and it then ends at once and is run again on a place to read."""
        _loop, reads, moves = self._places
        if self._held[session_id] is not moves:
            return False
        self._asked[session_id] = reads
        return True

    async def cancel(self) -> None:
        """Cancel every look of this loop and wait for them to end."""
        loop = asyncio.get_running_loop()
        under_way = [task for task in self._tasks.values() if task.get_loop() is loop]
        for task in under_way:
            task.cancel()
        await asyncio.gather(*under_way, return_exceptions=True)

    async def _run(self, session_id: str, reads: asyncio.Semaphore) -> bool:
        await reads.acquire()
        self._held[session_id] = reads
        try:
            look, counts = self._waiting.pop(session_id)
            while True:
                moved = await look(counts)
                place = self._asked.pop(session_id, None)
                if place is None:
                    return moved
                self._held.pop(session_id).release()
                await place.acquire()
                self._held[session_id] = place
                self._run_again.add(session_id)
        except Exception:
            logger.exception("the look at a tab failed session=%s", session_id)
            return False
        finally:
            held = self._held.pop(session_id, None)
            if held is not None:
                held.release()
            self._asked.pop(session_id, None)
            self._run_again.discard(session_id)

    def _forget(self, session_id: str, task: asyncio.Task[bool]) -> None:
        if self._tasks.get(session_id) is task:
            del self._tasks[session_id]
            self._waiting.pop(session_id, None)
