"""The rows of conversation records, kept as the events they became, so that a window is not read from disk again.

A record only grows by appended rows. A row read once is kept, and a later read takes from disk only the rows that
were appended since. Held by the history GET and the stream's replay (backend/jsonl/routes.py), read through
backend/jsonl/message_window.py. Safe to call from several threads.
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

# What all records together may keep. Measured on synthetic records: a window of 100 messages (1300 rows) is 0.6 MB
# here, and opening 50 records one after another grows the process by 45 MB at most at this value.
TOTAL_BYTES_LIMIT = 24 * 1024 * 1024
# A row whose events are larger than this is read again each time: after the tool results are cut short, what stays
# this large is a body (a document, an image) and not the text of a conversation.
ROW_BYTES_LIMIT = 256 * 1024
# What one kept row costs beside its bytes (the dict slot, the tuple, the two positions, the bytes header).
_ROW_OVERHEAD_BYTES = 200
# How much of the start and of the end of the newest row is compared to tell an appended record from a rewritten one.
_MARK_CHARS = 128


class RecordRowCache:
    """Events of record rows by file and position. `events_of(text, language)` turns one row into its events; what
    it returns is what is kept, and every read hands out its own copy."""

    def __init__(self, events_of: Callable[[str, str | None], list[dict]], *,
                 total_bytes_limit: int = TOTAL_BYTES_LIMIT, row_bytes_limit: int = ROW_BYTES_LIMIT) -> None:
        self._events_of = events_of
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
        opened = self._open(path, language)
        if opened is None:
            return
        record, stamp = opened
        position = self._start_position(record, stamp, end)
        newest_is_unknown = end is None and position is None
        while position is None or position > 0:
            kept = None if position is None else record.rows.get(position)
            if kept is not None:
                start, blob = kept
                yield marshal.loads(blob), start, position
                position = start
                continue
            for text, start, row_end in rows_backward(path, position):
                if newest_is_unknown:
                    record.tail = (stamp, row_end)
                    newest_is_unknown = False
                kept = record.rows.get(row_end)
                events = marshal.loads(kept[1]) if kept is not None else self._read_row(path, record, text, start,
                                                                                      row_end, language)
                yield events, start, row_end
                position = start
                if start in record.rows:
                    break
            else:
                return

    def _open(self, path: Path, language: str | None) -> tuple[_Record, _Stamp] | None:
        """What is kept of `path` and the state of the file now; None when the file cannot be read. What was kept is
        dropped unless the file is as it was, or has only grown behind the newest row read from it."""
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
                return record, stamp
            self._drop(path)
            record = self._records[path] = _Record(language, stamp)
            return record, stamp

    def _start_position(self, record: _Record, stamp: _Stamp, end: int | None) -> int | None:
        """Where reading starts when the cache can tell it; else `end` as given."""
        if end is None:
            # the newest row's end holds only for the file as it was when that row was found
            return record.tail[1] if record.tail is not None and record.tail[0] == stamp else None
        # `end` one byte short of a kept row's end: the rows wanted end where that row starts
        following = record.rows.get(end + 1)
        return end if following is None else following[0]

    def _read_row(self, path: Path, record: _Record, text: str, start: int, end: int,
                  language: str | None) -> list[dict]:
        events = self._events_of(text, language)
        blob = marshal.dumps(events)  # faster than pickle both ways, and an event holds only what JSON holds
        with self._lock:
            if record.mark is None or end >= record.mark.end:
                record.mark = _Mark(start, text[:_MARK_CHARS].encode(), end, (text[-_MARK_CHARS:] + "\n").encode())
            if (self._records.get(path) is record and end not in record.rows
                    and len(blob) <= self._row_bytes_limit and not any(map(_holds_image, events))):
                record.rows[end] = (start, blob)
                record.kept_bytes += len(blob) + _ROW_OVERHEAD_BYTES
                self._kept_bytes += len(blob) + _ROW_OVERHEAD_BYTES
                self._make_room(path, record)
        return events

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
                size = len(record.rows.pop(end)[1]) + _ROW_OVERHEAD_BYTES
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


@dataclass(frozen=True)
class _Mark:
    """The start and the end of the newest row read, with the positions of both."""
    start: int
    head: bytes
    end: int
    tail: bytes


@dataclass
class _Record:
    """What is kept of one file."""
    language: str | None
    stamp: _Stamp
    rows: dict[int, tuple[int, bytes]] = field(default_factory=dict)  # where a row ends → (where it starts, events)
    kept_bytes: int = 0
    mark: _Mark | None = None
    tail: tuple[_Stamp, int] | None = None  # where the newest complete row ends, in the file as stamped


def _has_only_grown(path: Path, record: _Record, stamp: _Stamp) -> bool:
    """Whether `path` is the file it was with bytes appended: the same file, longer, and the newest row read from it
    still where it was."""
    mark = record.mark
    if mark is None or (stamp.device, stamp.inode) != (record.stamp.device, record.stamp.inode):
        return False
    if stamp.size <= record.stamp.size:
        return False
    try:
        with path.open("rb") as handle:
            handle.seek(mark.start)
            if handle.read(len(mark.head)) != mark.head:
                return False
            handle.seek(mark.end - len(mark.tail))
            return handle.read(len(mark.tail)) == mark.tail
    except (OSError, ValueError):
        return False


def _holds_image(event: dict) -> bool:
    """Whether the event carries the body of an image (an attached image file; images in tool results are cut away
    before this)."""
    if event.get("type") != "attachment":
        return False
    content = (event.get("attachment") or {}).get("content")
    return isinstance(content, dict) and content.get("type") == "image"
