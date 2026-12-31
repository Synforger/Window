"""The line of tabs waiting to have their claude started, and the starts under way: up to `WAKE_SLOTS` run at once, and
the next of the line is started as soon as one ends, without waiting for a look. A tab whose start came to nothing
leaves the line and stands behind the others at the next look; the children of a tab join in once its claude is up, or
once a start of it came to nothing (there is then nothing to wait for: a child's report wakes its parent).

Used by `lost_patrol.py`; the order is `lost_judgement.wake_order`.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine
from dataclasses import replace

from backend.lost_resume.lost_judgement import Waking, wake_order

logger = logging.getLogger(__name__)


class WakeLine:
    """The starts under way and the tabs waiting for a free slot. Used from the event loop only.

    short_of_memory: asked before anything of the line is started.
    """

    def __init__(self, *, short_of_memory: Callable[[], bool]) -> None:
        self._short_of_memory = short_of_memory
        self._running: dict[str, asyncio.Task] = {}
        self._waiting: tuple[Waking, ...] = ()
        # The tabs with a mark whose claude is not up: their children come after them, until a start of one fails.
        self._to_come: set[str] = set()
        # When a start of a tab last came to nothing.
        self._missed_at: dict[str, float] = {}
        self._start_of: Callable[[str], Coroutine[object, object, bool] | None] = lambda _session_id: None

    def holds(self, session_id: str) -> bool:
        """Whether a start of the tab is under way."""
        return session_id in self._running

    def start(self, session_id: str, work: Coroutine[object, object, bool]) -> None:
        """Start `work`, which starts the tab's claude and answers whether it is up, without waiting for it. It takes a
        slot until it ends."""
        task = asyncio.create_task(work)
        self._running[session_id] = task
        task.add_done_callback(lambda finished: self._ended(session_id, finished))

    def stop_filling(self) -> None:
        """Start nothing from the line until it is offered again (= a look is reading the tabs anew)."""
        self._waiting = ()

    def offer(self, waiting: tuple[Waking, ...], to_come: set[str],
              start_of: Callable[[str], Coroutine[object, object, bool] | None]) -> None:
        """Take the line a look found and fill the free slots. `to_come` are the marked tabs whose claude is not up;
        `start_of` gives the work that starts a tab, None when it is no longer to be started."""
        self._waiting = tuple(replace(tab, missed_at=self._missed_at.get(tab.session_id, 0.0)) for tab in waiting)
        self._to_come = set(to_come)
        self._start_of = start_of
        self._fill()

    def forget(self, session_id: str) -> None:
        """The tab has no mark any more: what was kept of its starts is over."""
        self._missed_at.pop(session_id, None)

    def cancel(self) -> None:
        """Cancel the starts under way and start no other."""
        self.stop_filling()
        for task in list(self._running.values()):
            task.cancel()

    def _fill(self) -> None:
        to_come = (self._to_come | set(self._running)) - set(self._missed_at)
        for session_id in wake_order(self._waiting, being_woken=len(self._running),
                                     parents_to_come=frozenset(to_come),
                                     short_of_memory=self._short_of_memory()):
            self._waiting = tuple(tab for tab in self._waiting if tab.session_id != session_id)
            if session_id in self._running:
                continue
            work = self._start_of(session_id)
            if work is not None:
                self.start(session_id, work)

    def _ended(self, session_id: str, finished: asyncio.Task) -> None:
        self._running.pop(session_id, None)
        if finished.cancelled():
            return
        error = finished.exception()
        if error is not None:
            logger.error("lost resume: starting session=%s failed", session_id, exc_info=error)
        if error is None and finished.result():
            self._to_come.discard(session_id)
            self._missed_at.pop(session_id, None)
        else:
            self._missed_at[session_id] = time.time()
        self._fill()
