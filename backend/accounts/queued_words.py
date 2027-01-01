"""Which words given to a tab's claude are still in its queue, so that a move that stops the claude does not lose them.

Text that comes while Claude Code answers waits in its queue (a `queue-operation` `enqueue` row of the conversation
record) until a break of the turn, where it is read as a `queued_command` row, or until the turn ends, where it starts
the next one. Words count as read only when they are in the conversation that is carried over: a row that says them,
no later than the last row of the record written for the move. A row says a text when its words are that text: one that
merely holds it (a skill's instructions that contain a short answer) does not.

Used by `accounts/account_move.py` and `routes/operator_last.py`.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path

from backend.jsonl.jsonl_predicates import blocks_text, is_sidechain, unwrap_pasted
from backend.jsonl.jsonl_tail import split_jsonl_text

# The reason Claude Code writes on the row that takes a text out of its queue to read it in the turn under way
_READ_MIDWAY = "absorbed_mid_turn"
# Notices of background work: the work ends with the claude, so there is nothing left to tell
_NOTICE = "<task-notification"


def _flat(text: str) -> str:
    """The text without the wrapping of a paste, whitespace folded."""
    return " ".join(unwrap_pasted(text).split())


def _says(held: str, queued: str) -> bool:
    """Whether a row with the text `held` (folded) is the reading of `queued` (folded). The row of a slash command writes
    its name and its arguments apart."""
    if queued.startswith("/"):
        return f"<command-name>{queued.split(' ', 1)[0]}</command-name>" in held
    return held == queued


def _held_text(row: dict) -> str | None:
    """The text a row puts into the conversation: a prompt row's, or a queued one read midway. None for other rows."""
    if row.get("type") == "user":
        return blocks_text((row.get("message") or {}).get("content"))
    queued = row.get("attachment") if row.get("type") == "attachment" else None
    if isinstance(queued, dict) and queued.get("type") == "queued_command":
        return blocks_text(queued.get("prompt"))
    return None


def unread_words(rows: Sequence[dict], carried: frozenset[str], *, skip: Callable[[str], bool]) -> list[str]:
    """The queued texts of the record `rows` that the conversation with the row ids `carried` does not hold, in the order
    they came, as they were given (without the wrapping of a paste). Notices of background work and the texts `skip`
    says are left out. Nothing when no row of `rows` is carried over: what was read cannot be told then."""
    ends = [place for place, row in enumerate(rows) if row.get("uuid") in carried]
    return [text for _at, text in _waiting(rows, ends[-1], skip)] if ends else []


def _waiting(rows: Sequence[dict], end: int, skip: Callable[[str], bool]) -> list[tuple[str, str]]:
    """`(time, text)` of the queued texts no row up to the place `end` reads, in the order they came."""
    waiting: list[tuple[str, str, str]] = []           # (folded, text, time)
    for place, row in enumerate(rows):
        if is_sidechain(row):
            continue
        if row.get("type") == "queue-operation":
            content = row.get("content")
            if not isinstance(content, str) or not content.strip():
                continue
            text = unwrap_pasted(content)
            if row.get("operation") == "enqueue":
                if not text.lstrip().startswith(_NOTICE) and not skip(text):
                    waiting.append((_flat(text), text, str(row.get("timestamp") or "")))
            elif row.get("operation") == "remove" and row.get("reason") != _READ_MIDWAY:
                taken = next((entry for entry in waiting if entry[0] == _flat(text)), None)
                if taken is not None:
                    waiting.remove(taken)              # taken back: it is not to be read
        elif place <= end and (held := _held_text(row)) is not None:
            flat = _flat(held)                         # one row reads one of two texts that say the same
            read = next((entry for entry in waiting if _says(flat, entry[0])), None)
            if read is not None:
                waiting.remove(read)
    return [(at, text) for _folded, text, at in waiting]


def _rows(record: Path) -> list[dict]:
    rows: list[dict] = []
    for line in split_jsonl_text(record.read_text(encoding="utf-8", errors="replace")):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def read_unread_words(record: Path, written: Path, *, skip: Callable[[str], bool]) -> list[str]:
    """`unread_words` of the record `record` against the record `written` for the move. Blocking (files)."""
    carried = frozenset(uuid for row in _rows(written) if isinstance(uuid := row.get("uuid"), str))
    return unread_words(_rows(record), carried, skip=skip)


def read_waiting_words(record: Path, *, skip: Callable[[str], bool]) -> list[tuple[str, str]]:
    """`(time, text)` of the texts in the queue of the claude that writes `record`, which no row of it reads yet. Blocking
    (files)."""
    rows = _rows(record)
    return _waiting(rows, len(rows) - 1, skip)
