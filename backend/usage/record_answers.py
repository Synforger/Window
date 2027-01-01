"""The answers of one conversation record, kept so that the record is read once: a later look reads the lines added since.
Of an answer only what counting it needs is kept: its id, the times of its lines, its model, the token counts its cost
is figured from and the session that made it. Reads the record. Used by `account_cost.py`.
"""
from __future__ import annotations

import json
import logging
import sys
import time
from datetime import datetime

from backend.usage.appended_lines import AppendedLines
from backend.usage.model_cost import CACHE_WRITE_FIELDS, TOKEN_FIELDS

logger = logging.getLogger(__name__)


class KeptAnswer:
    """One line of an answer, as far as counting it needs (an `answer_accounts.Copy`). `tokens` are the counts of
    `TOKEN_FIELDS` and then of `CACHE_WRITE_FIELDS`. `producer` is the session that made the answer: the row's
    `session_id`, which a copy keeps (the `sessionId` beside it is rewritten to the copy's own), "" in a row without it.
    `cost` is what the table of prices `priced_by` makes of it, filled in by the one who counts."""

    __slots__ = ("message_id", "at", "model", "tokens", "producer", "cost", "priced_by")

    def __init__(self, message_id: str, at: float, model: str, tokens: tuple[int, ...], producer: str) -> None:
        self.message_id = message_id
        self.at = at
        self.model = model
        self.tokens = tokens
        self.producer = producer
        self.cost: float | None = None
        self.priced_by: dict | None = None


def usage_of(answer: KeptAnswer) -> dict:
    """The `usage` of `answer` as `model_cost` reads it."""
    return {**dict(zip(TOKEN_FIELDS, answer.tokens)),
            "cache_creation": dict(zip(CACHE_WRITE_FIELDS, answer.tokens[len(TOKEN_FIELDS):]))}


class RecordAnswers:
    """The answers of the record at `path`. One answer is written as several lines with times of their own, and which of
    them falls first within a span depends on the span: so every line with a time of its own is kept."""

    def __init__(self, path: str) -> None:
        self._path = path
        #: when the record was last asked for (`time.monotonic`)
        self.loaded_at = 0.0
        self._reset()

    def load(self, since: float, until: float) -> list[KeptAnswer]:
        """The answers of the record from `since` up to, not including, `until` (epoch seconds), each once: its first
        line within the span. A record that cannot be read gives none."""
        self.loaded_at = time.monotonic()
        try:
            restarted, lines = self._lines.load_new()
            if restarted:
                self._forget_answers()
            for line in lines:
                self._take(line)
        except OSError:
            logger.info("record not read for cost: %s", self._path, exc_info=True)
            self._reset()
            return []
        return self._within(since, until)

    def _reset(self) -> None:
        self._lines = AppendedLines(self._path)
        self._forget_answers()

    def _forget_answers(self) -> None:
        #: message id → the first line of the answer, and → its later lines that have times of their own
        self._first: dict[str, KeptAnswer] = {}
        self._later: dict[str, list[KeptAnswer]] = {}

    def _within(self, since: float, until: float) -> list[KeptAnswer]:
        found: list[KeptAnswer] = []
        for message_id, answer in self._first.items():
            if since <= answer.at < until:
                found.append(answer)
                continue
            for later in self._later.get(message_id, ()):
                if since <= later.at < until:
                    found.append(later)
                    break
        return found

    def _take(self, line: bytes) -> None:
        if b'"assistant"' not in line:
            return
        try:
            row = json.loads(line.decode("utf-8", errors="replace"))
        except ValueError:
            return
        if not isinstance(row, dict) or row.get("type") != "assistant":
            return
        message = row.get("message") if isinstance(row.get("message"), dict) else {}
        at = _epoch(row.get("timestamp"))
        if at is None:
            return
        message_id = str(message.get("id") or "")
        first = self._first.get(message_id)
        if first is not None and (at == first.at or any(at == kept.at for kept in self._later.get(message_id, ()))):
            return
        answer = _kept(message_id, at, message, str(row.get("session_id") or ""), first)
        if first is None:
            self._first[message_id] = answer
        else:
            self._later.setdefault(message_id, []).append(answer)


def _kept(message_id: str, at: float, message: dict, producer: str, first: KeptAnswer | None) -> KeptAnswer:
    """The line as it is kept. What it shares with the first line of its answer is held once."""
    usage = message.get("usage") if isinstance(message.get("usage"), dict) else {}
    split = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
    tokens = (*(_count(usage.get(name)) for name in TOKEN_FIELDS),
              *(_count(split.get(name)) for name in CACHE_WRITE_FIELDS))
    if first is not None:
        message_id = first.message_id
        tokens = first.tokens if tokens == first.tokens else tokens
    return KeptAnswer(message_id, at, sys.intern(str(message.get("model") or "")), tokens, sys.intern(producer))


def _count(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def _epoch(stamp: object) -> float | None:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
