"""Runs the looks of a patrol at its tabs side by side: a few at once, one at a time for a tab. A round starts them and
may leave them running; a tab whose earlier look is running is skipped by the next round, so one tab that is waited on
holds no other back.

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
    """The looks under way, at most `limit` of them running. A look is given whether it counts (the caller's word for
    a look on its interval) when it runs."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._tasks: dict[str, asyncio.Task[bool]] = {}
        # What the look of a tab that waits for a place is to run, and whether it counts.
        self._waiting: dict[str, tuple[Look, bool]] = {}
        # A semaphore belongs to the loop it was first waited on in, so it is made again for another loop.
        self._slots: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None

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
        if self._slots is None or self._slots[0] is not loop:
            self._slots = (loop, asyncio.Semaphore(self._limit))
        self._waiting[session_id] = (look, counts)
        task = loop.create_task(self._run(session_id, self._slots[1]))
        self._tasks[session_id] = task
        task.add_done_callback(lambda done: self._forget(session_id, done))
        return task

    async def cancel(self) -> None:
        """Cancel every look of this loop and wait for them to end."""
        loop = asyncio.get_running_loop()
        under_way = [task for task in self._tasks.values() if task.get_loop() is loop]
        for task in under_way:
            task.cancel()
        await asyncio.gather(*under_way, return_exceptions=True)

    async def _run(self, session_id: str, slots: asyncio.Semaphore) -> bool:
        async with slots:
            look, counts = self._waiting.pop(session_id)
            try:
                return await look(counts)
            except Exception:
                logger.exception("the look at a tab failed session=%s", session_id)
                return False

    def _forget(self, session_id: str, task: asyncio.Task[bool]) -> None:
        if self._tasks.get(session_id) is task:
            del self._tasks[session_id]
            self._waiting.pop(session_id, None)
