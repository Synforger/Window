"""The line of the request log ends with the time the request took to the head of its reply, after the phases it noted.

`backend.main` puts it on the handler of `uvicorn.access`; the value is the one `server_timing` measured. uvicorn
writes the line while it sends the head of the reply, so what comes after the head (the body of a large file, the
whole life of a stream) is not in the value, which is why it is written as `head=`.
"""
from __future__ import annotations

import logging

from backend.observability.server_timing import head_ms, phases_ms

#: A phase shorter than this says nothing of a slow request and is left out of the line.
SHORTEST_PHASE_MS = 1.0


class HeadTimeFormatter(logging.Formatter):
    """A line of the request log with ` head=12.3ms` at its end, and before it the phases (` guard=8.1ms thread_wait=2.0ms`).
    Phases can lie inside one another or run side by side, so they do not add up to the head.

    A reply that did not pass the timing (a refusal of an outer door, the 500 of a failure nobody handled) keeps the
    line without it: no value is better than a made up one.
    """

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        elapsed_ms = head_ms()
        if elapsed_ms is None:
            return line
        phases = "".join(f" {name}={spent:.1f}ms" for name, spent in phases_ms().items() if spent >= SHORTEST_PHASE_MS)
        return f"{line}{phases} head={elapsed_ms:.1f}ms"
