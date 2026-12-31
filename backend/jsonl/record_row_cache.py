"""The long rows of conversation records, kept as the events they became, so that they are not parsed again.

A record only grows by appended rows, and what makes a window slow to read is its long rows (an image in a tool
result is a row of megabytes, cut away again before the screen is sent it). Those are kept; the short rows are read
from disk each time, at no cost beside reading them. Held by the history GET and the stream's replay
(backend/jsonl/routes.py), read through backend/jsonl/message_window.py. Safe to call from several threads.
"""
from __future__ import annotations

import marshal
import os
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from backend.jsonl.jsonl_tail import rows_backward

# A row whose line is shorter than this (in characters) is not kept. Measured: at this length keeping a row costs 3% of
# parsing it, and parsing a shorter one takes under 0.1 ms; below it the cost of keeping shows in a first read.
KEEP_ROW_CHARS_MIN = 32 * 1024
# What all records together may keep. Measured on synthetic records: a window with 22 image rows keeps about 20 KB, so
# this holds the windows of far more tabs than are open, with room for long rows whose events stay long.
TOTAL_BYTES_LIMIT = 8 * 1024 * 1024
# A row whose events are larger than this is read again each time: after the tool results are cut short, what stays
# this large is a body (a document, an image) and not the text of a conversation.
ROW_BYTES_LIMIT = 256 * 1024
# What one kept row costs beside its events (the dict slot, the object, the start and the end of its line).
_ROW_OVERHEAD_BYTES = 600
# How much of the start and of the end of a kept row's line is compared to tell an appended record from a rewritten one.
_MARK_CHARS = 128


class RecordRowCache:
    """Events of the long rows of records, by file and position. `events_of(text, language)` turns one row into its
    events; what it returns is what is kept, and every read hands out its own copy."""

    def __init__(self, events_of: Callable[[str, str | None], list[dict]], *,
                 keep_row_chars_min: int = KEEP_ROW_CHARS_MIN, total_bytes_limit: int = TOTAL_BYTES_LIMIT,
                 row_bytes_limit: int = ROW_BYTES_LIMIT) -> None:
        self._events_of = events_of
        self._keep_row_chars_min = keep_row_chars_min
        self._total_bytes_limit = total_bytes_limit
        self._row_bytes_limit = row_bytes_limit
        self._records: OrderedDict[Path, _Record] = OrderedDict()  # least recently read first
        self._kept_bytes = 0
        self._lock = threading.Lock()

    @property
    def kept_bytes(self) -> int:
        with self._lock:
            return self._kept_bytes

    def rows_backward(self, path: Path, end: int | None,
                      language: str | None) -> Iterator[tuple[list[dict], int, int]]:
        """The complete rows of `path` that end at or before `end` (None: the end of the file), newest first, as
        (events, where the row starts, where it ends). The same rows as `jsonl_tail.rows_backward`. Blocking."""
        record = self._open(path, language)
        if record is None:
            return
        position = end
        # `end` one byte short of a kept row's end: the rows wanted end where that row starts
        if end is not None and (following := record.rows.get(end + 1)) is not None:
            position = following.start
        # A record with no long row costs nothing here beside reading it: the empty table is not looked into.
        rows, events_of, keep_min = record.rows, self._events_of, self._keep_row_chars_min
        while position is None or position > 0:
            if rows and (kept := rows.get(position)) is not None:  # no row is filed under None
                yield marshal.loads(kept.events), kept.start, position
                position = kept.start
                continue
            for text, start, row_end in rows_backward(path, position):
                if rows and (kept := rows.get(row_end)) is not None:  # the newest row is met on disk first
                    events = marshal.loads(kept.events)
                else:
                    events = events_of(text, language)
                    if len(text) >= keep_min:
                        self._keep(path, record, text, start, row_end, events)
                yield events, start, row_end
                position = start
                if rows and start in rows:
                    break
            else:
                return

    def _open(self, path: Path, language: str | None) -> _Record | None:
        """What is kept of `path`; None when the file cannot be read. What was kept is dropped unless the file is as
        it was, or has only grown behind the rows kept."""
        with self._lock:
            try:
                status = os.stat(path)
            except OSError:
                self._drop(path)
                return None
            stamp = _Stamp(status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, status.st_ctime_ns)
            record = self._records.get(path)
            if record is not None and record.language == language and (
                    record.stamp == stamp or _has_only_grown(path, record, stamp)):
                record.stamp = stamp
                self._records.move_to_end(path)
                return record
            self._drop(path)
            record = self._records[path] = _Record(language, stamp)
            return record

    def _keep(self, path: Path, record: _Record, text: str, start: int, end: int, events: list[dict]) -> None:
        blob = marshal.dumps(events)  # faster than pickle both ways, and an event holds only what JSON holds
        if len(blob) > self._row_bytes_limit or any(map(_holds_image, events)):
            return
        row = _Row(start, blob, text[:_MARK_CHARS].encode(), (text[-_MARK_CHARS:] + "\n").encode())
        with self._lock:
            if self._records.get(path) is record and end not in record.rows:
                record.rows[end] = row
                record.kept_bytes += len(blob) + _ROW_OVERHEAD_BYTES
                self._kept_bytes += len(blob) + _ROW_OVERHEAD_BYTES
                self._make_room(path, record)

    def _make_room(self, current: Path, record: _Record) -> None:
        """Called with the lock held. Drops the records read longest ago; when `current` alone is over the limit,
        drops the older half of its rows."""
        while self._kept_bytes > self._total_bytes_limit:
            other = next((path for path in self._records if path != current), None)
            if other is not None:
                self._drop(other)
                continue
            ends = sorted(record.rows)
            for end in ends[:max(1, len(ends) // 2)]:
                size = len(record.rows.pop(end).events) + _ROW_OVERHEAD_BYTES
                record.kept_bytes -= size
                self._kept_bytes -= size

    def _drop(self, path: Path) -> None:
        """Called with the lock held."""
        record = self._records.pop(path, None)
        if record is not None:
            self._kept_bytes -= record.kept_bytes


@dataclass(frozen=True)
class _Stamp:
    """The state of a file as `stat` tells it."""
    device: int
    inode: int
    size: int
    modified_ns: int
    changed_ns: int


@dataclass(frozen=True, slots=True)
class _Row:
    """One kept row: where its line starts, its events, and the start and the end of its line as the file holds them."""
    start: int
    events: bytes
    head: bytes
    tail: bytes


@dataclass
class _Record:
    """What is kept of one file."""
    language: str | None
    stamp: _Stamp
    rows: dict[int, _Row] = field(default_factory=dict)  # by where the row ends
    kept_bytes: int = 0


def _has_only_grown(path: Path, record: _Record, stamp: _Stamp) -> bool:
    """Whether `path` is the file it was with bytes appended: the same file, longer, and every kept row still where it
    was. The rows that are not kept are read from the file anyway."""
    if (stamp.device, stamp.inode) != (record.stamp.device, record.stamp.inode) or stamp.size <= record.stamp.size:
        return False
    try:
        with path.open("rb", buffering=0) as handle:
            descriptor = handle.fileno()
            return all(os.pread(descriptor, len(row.head), row.start) == row.head
                       and os.pread(descriptor, len(row.tail), end - len(row.tail)) == row.tail
                       for end, row in record.rows.items())
    except (OSError, ValueError):
        return False


def _holds_image(event: dict) -> bool:
    """Whether the event carries the body of an image (an attached image file; images in tool results are cut away
    before this)."""
    if event.get("type") != "attachment":
        return False
    content = (event.get("attachment") or {}).get("content")
    return isinstance(content, dict) and content.get("type") == "image"
