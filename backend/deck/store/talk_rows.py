"""Rows of `talks`. Reads and writes the table only. Used by `service/talk_service.py`.
"""
from __future__ import annotations

import sqlite3

from backend.deck.talk import Talk, TalkState, TalkVia


def _talk(row: sqlite3.Row) -> Talk:
    return Talk(row["id"], row["item_id"], row["words"], row["sent_at"], TalkVia(row["via"]), row["tab"], row["tab_name"], TalkState(row["state"]),
                row["reply"], row["replied_at"])


def add(connection: sqlite3.Connection, item_id: int, words: str, at: str, via: TalkVia, tab: str, tab_name: str) -> int:
    """Keep a sentence that waits for its answer. → its number."""
    cursor = connection.execute("INSERT INTO talks (item_id, words, sent_at, via, tab, tab_name, state) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (item_id, words, at, via.value, tab, tab_name, TalkState.WAITING.value))
    return int(cursor.lastrowid or 0)


def get(connection: sqlite3.Connection, talk_id: int) -> Talk | None:
    row = connection.execute("SELECT * FROM talks WHERE id = ?", (talk_id,)).fetchone()
    return _talk(row) if row is not None else None


def list_of_item(connection: sqlite3.Connection, item_id: int) -> list[Talk]:
    """The talks of a row, the oldest first."""
    return [_talk(row) for row in connection.execute("SELECT * FROM talks WHERE item_id = ? ORDER BY id", (item_id,))]


def set_tab(connection: sqlite3.Connection, talk_id: int, tab: str, tab_name: str) -> None:
    connection.execute("UPDATE talks SET tab = ?, tab_name = ? WHERE id = ?", (tab, tab_name, talk_id))


def finish(connection: sqlite3.Connection, talk_id: int, state: TalkState, reply: str | None, at: str) -> bool:
    """End a talk that waits; one that was ended before is left as it is. → whether it was ended now."""
    cursor = connection.execute("UPDATE talks SET state = ?, reply = ?, replied_at = ? WHERE id = ? AND state = ?",
                                (state.value, reply, at, talk_id, TalkState.WAITING.value))
    return cursor.rowcount > 0


def delete(connection: sqlite3.Connection, talk_id: int) -> None:
    connection.execute("DELETE FROM talks WHERE id = ?", (talk_id,))
