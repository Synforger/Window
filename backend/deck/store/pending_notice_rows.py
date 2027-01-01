"""Rows of `pending_notices` as `PendingNotice` values: keep one, list those not yet delivered, mark one delivered, count an
attempt, give one up, change whom it is owed to or what it says, read one by its id (any, or only while it is owed). Reads and writes the table only. Used by `service/pending_notice_service.py`.
"""
from __future__ import annotations

import sqlite3

from backend.deck.notice import Notice
from backend.deck.pending_notice import PendingNotice
from backend.deck.vocabulary import NoticeKind


_COLUMNS = "id, kind, to_party, item_id, detail, created_at, attempts, last_attempt_at"


def _pending_of(row: sqlite3.Row) -> PendingNotice:
    return PendingNotice(row["id"], Notice(NoticeKind(row["kind"]), row["to_party"], row["item_id"], row["detail"]),
                         row["created_at"], row["attempts"], row["last_attempt_at"])


def add(connection: sqlite3.Connection, notice: Notice, created_at: str) -> int:
    """Keep a notice. → its line's id."""
    cursor = connection.execute(
        "INSERT INTO pending_notices (kind, to_party, item_id, detail, created_at) VALUES (?, ?, ?, ?, ?)",
        (notice.kind.value, notice.to, notice.item_id, notice.detail, created_at),
    )
    return int(cursor.lastrowid)


def list_open(connection: sqlite3.Connection) -> list[PendingNotice]:
    """The notices neither delivered nor given up, oldest first. A line of a kind Deck no longer sends (`forked`, owed when Deck stopped making
    forks) is left out: it was a message to a fork that is not made any more."""
    kinds = [kind.value for kind in NoticeKind]
    rows = connection.execute(
        f"SELECT {_COLUMNS} FROM pending_notices "
        f"WHERE delivered_at IS NULL AND gave_up_at IS NULL AND kind IN ({', '.join('?' * len(kinds))}) ORDER BY id", kinds
    )
    return [_pending_of(row) for row in rows]


def get_open(connection: sqlite3.Connection, notice_id: int) -> PendingNotice | None:
    """The line `notice_id` while it is neither delivered nor given up, else None."""
    row = connection.execute(
        f"SELECT {_COLUMNS} FROM pending_notices WHERE id = ? AND delivered_at IS NULL AND gave_up_at IS NULL", (notice_id,)).fetchone()
    return None if row is None or row["kind"] not in {kind.value for kind in NoticeKind} else _pending_of(row)


def get(connection: sqlite3.Connection, notice_id: int) -> PendingNotice | None:
    """The line `notice_id` whatever became of it, or None for an id that was never kept (a kind Deck no longer sends is read as None too)."""
    row = connection.execute(f"SELECT {_COLUMNS} FROM pending_notices WHERE id = ?", (notice_id,)).fetchone()
    if row is None or row["kind"] not in {kind.value for kind in NoticeKind}:
        return None
    return _pending_of(row)


def sent_details(connection: sqlite3.Connection, kind: NoticeKind) -> list[tuple[str, str]]:
    """The (tab, detail) of every notice of `kind` that was ever kept, delivered or not: what was said is not said twice."""
    return [(row["to_party"], row["detail"]) for row in connection.execute("SELECT to_party, detail FROM pending_notices WHERE kind = ? ORDER BY id", (kind.value,))]


def lines_of(connection: sqlite3.Connection, kind: NoticeKind) -> list[PendingNotice]:
    """Every line of `kind` ever kept, whatever became of it, oldest first."""
    rows = connection.execute(f"SELECT {_COLUMNS} FROM pending_notices WHERE kind = ? ORDER BY id", (kind.value,))
    return [_pending_of(row) for row in rows]


def given_up_since(connection: sqlite3.Connection, since: str, days: int) -> list[PendingNotice]:
    """The lines given up at `since` or later after being kept for more than `days` days (not the ones taken back sooner), oldest first."""
    kinds = [kind.value for kind in NoticeKind]
    rows = connection.execute(
        f"SELECT {_COLUMNS} FROM pending_notices "
        f"WHERE gave_up_at >= ? AND julianday(gave_up_at) - julianday(created_at) > ? AND kind IN ({', '.join('?' * len(kinds))}) ORDER BY id", (since, days, *kinds))
    return [_pending_of(row) for row in rows]


def readdress(connection: sqlite3.Connection, notice_id: int, to: str) -> None:
    connection.execute("UPDATE pending_notices SET to_party = ? WHERE id = ?", (to, notice_id))


def reword(connection: sqlite3.Connection, notice_id: int, detail: str) -> None:
    """Replace what the line says."""
    connection.execute("UPDATE pending_notices SET detail = ? WHERE id = ?", (detail, notice_id))


def mark_delivered(connection: sqlite3.Connection, notice_id: int, at: str) -> None:
    connection.execute("UPDATE pending_notices SET delivered_at = ?, last_attempt_at = ? WHERE id = ?", (at, at, notice_id))


def count_attempt(connection: sqlite3.Connection, notice_id: int, at: str) -> None:
    connection.execute(
        "UPDATE pending_notices SET attempts = attempts + 1, last_attempt_at = ? WHERE id = ?", (at, notice_id)
    )


def give_up(connection: sqlite3.Connection, notice_id: int, at: str) -> None:
    connection.execute("UPDATE pending_notices SET gave_up_at = ? WHERE id = ?", (at, notice_id))
