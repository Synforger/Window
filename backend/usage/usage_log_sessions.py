"""Which account each conversation was on and when, from the usage-window log (`rate_limits_log`): every row of it
names the conversation, the account and the time. Reads the log, once as far as it goes, and keeps these three alone.
Used by `answer_accounts.py`.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from bisect import insort
from collections.abc import Iterable

from backend.usage.appended_lines import AppendedLines

logger = logging.getLogger(__name__)


class UsageLogSessions:
    """The rows of the log at `path`, by conversation."""

    def __init__(self, path: str) -> None:
        self._path = os.path.expanduser(path)
        self._lines = AppendedLines(self._path)
        self._lock = threading.Lock()
        self._rows: dict[str, list[tuple[float, str]]] = {}
        self._starts = 0

    def reading(self) -> int:
        """Read what was added to the log → how many times the reading has started over. Another number than before
        says that the rows read earlier were dropped."""
        with self._lock:
            self._read()
            return self._starts

    def load(self, sessions: Iterable[str]) -> dict[str, list[tuple[float, str]]]:
        """Each of `sessions` that the log holds → its (epoch seconds, account id) rows in the order of time. Without a
        log that can be read, nothing."""
        with self._lock:
            self._read()
            return {session: list(self._rows[session]) for session in sessions if session in self._rows}

    def _read(self) -> None:
        try:
            restarted, lines = self._lines.load_new()
            if restarted:
                self._rows = {}
                self._starts += 1
            for line in lines:
                self._take(line)
        except OSError:
            logger.info("usage-window log not read: %s", self._path, exc_info=True)

    def _take(self, line: bytes) -> None:
        try:
            row = json.loads(line.decode("utf-8", errors="replace"))
            session, account, at = str(row["session_id"]), str(row["account_id"] or ""), float(row["timestamp"])
        except (ValueError, KeyError, TypeError):
            return
        if session and account:
            insort(self._rows.setdefault(session, []), (at, account))
