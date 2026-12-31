"""Rows of `talks`. Reads and writes the table only. Used by `service/talk_service.py`.
"""
from __future__ import annotations

import sqlite3
from typing import Sequence

from backend.deck.talk import UNSENT_STATES, Talk, TalkState, TalkVia


def _talk(row: sqlite3.Row) -> Talk:
    return Talk(row["id"], row["item_id"], row["words"], row["sent_at"], TalkVia(row["via"]), row["tab"], row["tab_name"], TalkState(row["state"]),
                row["reply"], row["replied_at"], row["reason"], row["seen_at"])


def add(connection: sqlite3.Connection, item_id: int, words: str, at: str, via: TalkVia, tab: str, tab_name: str, state: TalkState) -> int:
    """Keep a sentence. → its number."""
    cursor = connection.execute("INSERT INTO talks (item_id, words, sent_at, via, tab, tab_name, state) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (item_id, words, at, via.value, tab, tab_name, state.value))
    return int(cursor.lastrowid or 0)


def get(connection: sqlite3.Connection, talk_id: int) -> Talk | None:
    row = connection.execute("SELECT * FROM talks WHERE id = ?", (talk_id,)).fetchone()
    return _talk(row) if row is not None else None


def list_of_item(connection: sqlite3.Connection, item_id: int) -> list[Talk]:
    """The talks of a row, the oldest first."""
    return [_talk(row) for row in connection.execute("SELECT * FROM talks WHERE item_id = ? ORDER BY id", (item_id,))]


def set_tab(connection: sqlite3.Connection, talk_id: int, tab: str, tab_name: str) -> None:
    connection.execute("UPDATE talks SET tab = ?, tab_name = ? WHERE id = ?", (tab, tab_name, talk_id))


def _marks(states: tuple[TalkState, ...]) -> str:
    return ", ".join("?" for _ in states)


def list_in_states(connection: sqlite3.Connection, states: tuple[TalkState, ...]) -> list[Talk]:
    """The talks of every row that are in one of `states`, the oldest first."""
    found = connection.execute(f"SELECT * FROM talks WHERE state IN ({_marks(states)}) ORDER BY id", tuple(state.value for state in states))
    return [_talk(row) for row in found]


def list_unseen(connection: sqlite3.Connection) -> list[Talk]:
    """The answers of every row that the operator has not seen (`Talk.is_unseen`), the oldest first."""
    found = connection.execute("SELECT * FROM talks WHERE state = ? AND seen_at IS NULL ORDER BY id", (TalkState.ANSWERED.value,))
    return [talk for talk in map(_talk, found) if talk.is_unseen]


def mark_seen(connection: sqlite3.Connection, item_id: int, talk_ids: Sequence[int], at: str) -> int:
    """Say that the operator saw the answers of the talks `talk_ids` of a row; one already seen keeps its time. → how many were marked now."""
    cursor = connection.execute(
        f"UPDATE talks SET seen_at = ? WHERE item_id = ? AND state = ? AND seen_at IS NULL AND id IN ({', '.join('?' for _ in talk_ids)})",
        (at, item_id, TalkState.ANSWERED.value, *talk_ids))
    return cursor.rowcount


def finish(connection: sqlite3.Connection, talk_id: int, state: TalkState, reply: str | None, at: str, ended: tuple[TalkState, ...]) -> bool:
    """End a talk that is in one of the states `ended`; another one is left as it is. → whether it was ended now."""
    cursor = connection.execute(f"UPDATE talks SET state = ?, reply = ?, replied_at = ?, reason = '' WHERE id = ? AND state IN ({_marks(ended)})",
                                (state.value, reply, at, talk_id, *(found.value for found in ended)))
    return cursor.rowcount > 0


def arrive(connection: sqlite3.Connection, talk_id: int, reason: str) -> bool:
    """The words on their way are in the tab, or kept for it: the talk waits for the answer. → whether it was on its way still."""
    cursor = connection.execute("UPDATE talks SET state = ?, reason = ? WHERE id = ? AND state = ?",
                                (TalkState.WAITING.value, reason, talk_id, TalkState.SENDING.value))
    return cursor.rowcount > 0


def miss(connection: sqlite3.Connection, talk_id: int, state: TalkState, reason: str) -> bool:
    """The words on their way are not known to be in the tab (`state` is one of `UNSENT_STATES`); a talk that was answered is left. → whether it
    was written."""
    cursor = connection.execute("UPDATE talks SET state = ?, reason = ?, reply = NULL, replied_at = NULL WHERE id = ? AND state != ?",
                                (state.value, reason, talk_id, TalkState.ANSWERED.value))
    return cursor.rowcount > 0


def send_again(connection: sqlite3.Connection, talk_id: int, at: str, tab: str, tab_name: str) -> bool:
    """Put words that are not known to be in a tab on their way once more. → False when they are not in such a state (another call took them)."""
    cursor = connection.execute(
        f"UPDATE talks SET state = ?, reason = '', sent_at = ?, tab = ?, tab_name = ? WHERE id = ? AND state IN ({_marks(UNSENT_STATES)})",
        (TalkState.SENDING.value, at, tab, tab_name, talk_id, *(found.value for found in UNSENT_STATES)))
    return cursor.rowcount > 0


def delete_unsent(connection: sqlite3.Connection, item_id: int, talk_id: int) -> bool:
    """Delete a talk of a row whose words are not known to be in a tab. → False when there is no such talk in such a state (another call took it)."""
    cursor = connection.execute(f"DELETE FROM talks WHERE id = ? AND item_id = ? AND state IN ({_marks(UNSENT_STATES)})",
                                (talk_id, item_id, *(found.value for found in UNSENT_STATES)))
    return cursor.rowcount > 0


def delete(connection: sqlite3.Connection, talk_id: int) -> None:
    connection.execute("DELETE FROM talks WHERE id = ?", (talk_id,))
