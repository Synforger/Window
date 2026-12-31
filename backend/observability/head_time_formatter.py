"""The line of the request log ends with the time the request took to the head of its reply.

`backend.main` puts it on the handler of `uvicorn.access`; the value is the one `server_timing` measured. uvicorn
writes the line while it sends the head of the reply, so what comes after the head (the body of a large file, the
whole life of a stream) is not in the value, which is why it is written as `head=`.
"""
from __future__ import annotations

import logging

from backend.observability.server_timing import head_ms


class HeadTimeFormatter(logging.Formatter):
    """A line of the request log with ` head=12.3ms` at its end.

    A reply that did not pass the timing (a refusal of an outer door, the 500 of a failure nobody handled) keeps the
    line without it: no value is better than a made up one.
    """

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        elapsed_ms = head_ms()
        return line if elapsed_ms is None else f"{line} head={elapsed_ms:.1f}ms"
