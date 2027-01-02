"""The answers of the conversation records the actuals of a row are counted from, kept between counts: a record is read once
and a later count reads only the lines added since. The count of the rows at work looks at the same records every ten
minutes, and reading them whole kept the interpreter from every other request for as long as it took. A record that was
replaced or cut short is read anew, one read at another table of prices too, and one no count asked for in a day is
forgotten. Reads the records. Used by `actual_fill.py`.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from backend.deck.rules.dates import parse_time
from backend.usage import record_cost
from backend.usage.appended_lines import AppendedLines

logger = logging.getLogger(__name__)

#: A record no count asked for in this long is forgotten (its row was done, or the tab went on in another conversation)
FORGET_AFTER_SEC = 24 * 60 * 60


class Record(NamedTuple):
    """What a count takes from one record: the answers with their cost, and of every answer that has a time its message id,
    the session that made it and the time."""

    costed: record_cost.Answers
    timed: tuple[tuple[object, str, datetime], ...]


class KeptRecords:
    """The records read so far, by their path."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._kept: dict[Path, _KeptRecord] = {}

    def load(self, path: Path, prices: dict) -> Record:
        """What the record at `path` holds now, its answers priced by `prices`. One that cannot be read holds nothing."""
        now = time.monotonic()
        with self._lock:
            for idle in [other for other, kept in self._kept.items() if kept.loaded_at < now - FORGET_AFTER_SEC]:
                del self._kept[idle]
            kept = self._kept.setdefault(path, _KeptRecord(path))
            kept.loaded_at = now
        return kept.load(prices)


class _KeptRecord:
    def __init__(self, path: Path) -> None:
        self._path = path
        # two counts may ask for one record at once: the second waits and finds it read
        self._lock = threading.Lock()
        self.loaded_at = time.monotonic()
        self._start_over(None)

    def load(self, prices: dict) -> Record:
        with self._lock:
            if prices != self._prices:
                self._start_over(prices)
            try:
                restarted, lines = self._lines.load_new()
                if restarted:
                    self._forget_answers()
                for line in lines:
                    self._take(line)
            except OSError:
                logger.info("record not read for its answers: %s", self._path, exc_info=True)
                self._start_over(prices)
            if self._record is None:
                self._record = Record(record_cost.by_time(self._costed), tuple(self._timed))
            return self._record

    def _start_over(self, prices: dict | None) -> None:
        self._prices = prices
        self._lines = AppendedLines(str(self._path))
        self._forget_answers()

    def _forget_answers(self) -> None:
        self._costed: list[record_cost.Answer] = []
        self._timed: list[tuple[object, str, datetime]] = []
        #: what the lines taken so far make, until another is taken
        self._record: Record | None = None

    def _take(self, line: bytes) -> None:
        if b'"assistant"' not in line:
            return
        try:
            row = json.loads(line.decode("utf-8", errors="replace"))
        except ValueError:
            return
        if not isinstance(row, dict):
            return
        if (answer := record_cost.answer_of_row(row, self._prices)) is not None:
            self._costed.append(answer)
            self._record = None
        message = row.get("message")
        if row.get("type") != "assistant" or not isinstance(message, dict):
            return
        stamp = row.get("timestamp")
        if (moment := parse_time(stamp if isinstance(stamp, str) else None)) is not None:
            self._timed.append((message.get("id"), str(row.get("session_id") or ""), moment))
            self._record = None
