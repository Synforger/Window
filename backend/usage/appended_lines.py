"""The complete lines added to one file since it was last looked at, so that a long record or log is read once. Reads the
file and keeps where it stopped. Used by `record_logins.py` and `usage_log_sessions.py`.
"""
from __future__ import annotations

import os
from collections.abc import Iterator

#: A file is read in pieces of this size, so that one of hundreds of megabytes never sits in memory whole
READ_CHUNK_BYTES = 4 * 1024 * 1024


class AppendedLines:
    """The lines added to the file at `path`. A line without its newline is still being written and waits."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._file: tuple[int, int] | None = None
        self._offset = 0

    def load_new(self) -> tuple[bool, Iterator[bytes]]:
        """→ (whether the reading starts over, the lines not read yet). It starts over on the first look and when the
        file is another one or a shorter one than before: what was made of the earlier lines is then to be dropped.
        Raises OSError when the file cannot be read."""
        status = os.stat(self._path)
        found = (status.st_dev, status.st_ino)
        restarted = found != self._file or status.st_size < self._offset
        if restarted:
            self._file, self._offset = found, 0
        return restarted, self._lines(status.st_size)

    def _lines(self, size: int) -> Iterator[bytes]:
        if size == self._offset:
            return
        carry = b""
        with open(self._path, "rb") as handle:
            handle.seek(self._offset)
            while chunk := handle.read(READ_CHUNK_BYTES):
                lines = (carry + chunk).split(b"\n")
                carry = lines.pop()
                for line in lines:
                    self._offset += len(line) + 1
                    yield line
