"""The threads `asyncio.to_thread` runs on, which note in the timing of the request what its work waited for.

Every door of the backend shares these threads, so a request can stand still because all of them are taken, with nothing
slow of its own. `backend.main` makes them the default ones of the event loop; the phases are written at the end of the
line of the request log (`head_time_formatter.py`).
"""
from __future__ import annotations

import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
from typing import Any, Callable

from backend.observability.server_timing import add

#: From the call to the moment a thread took it up.
THREAD_WAIT = "thread_wait"
#: The time in the thread, and the part of it the thread had a CPU: far apart, the work waited (a lock, a file, a busy machine).
THREAD_RUN = "thread_run"
THREAD_CPU = "thread_cpu"


class TimedThreads(ThreadPoolExecutor):
    """A `ThreadPoolExecutor` of the same size as the one asyncio makes by itself, with the three phases noted."""

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        request = copy_context()
        asked_at = time.perf_counter()

        def run() -> Any:
            began_at, cpu_from = time.perf_counter(), time.thread_time()
            request.run(add, THREAD_WAIT, (began_at - asked_at) * 1000.0)
            try:
                return fn(*args, **kwargs)
            finally:
                request.run(add, THREAD_RUN, (time.perf_counter() - began_at) * 1000.0)
                request.run(add, THREAD_CPU, (time.thread_time() - cpu_from) * 1000.0)

        return super().submit(run)
