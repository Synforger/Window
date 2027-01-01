"""Rows of `spent_parts`, what each row of the book has used, as `SpentPart` values: read the parts of one row or of all,
write the parts of a row in place of the ones it had. A hidden row's parts are read like any other. Reads and writes the
table only. Used by `service/`.
"""
from __future__ import annotations

import sqlite3
from typing import Sequence

from backend.deck.rules.spent_part import SpentPart
from backend.deck.store.deck_database import BookConnection

_FIELDS = ("side", "account", "machine", "day", "pct", "cost_per_pct", "hours", "assumed", "provisional", "hour")
_SELECT = f"SELECT item_id, {', '.join(_FIELDS)} FROM spent_parts"


def _part(row: sqlite3.Row) -> SpentPart:
    values = {name: row[name] for name in _FIELDS}
    values["assumed"], values["provisional"] = bool(values["assumed"]), bool(values["provisional"])
    return SpentPart(**values)


def of_item(connection: sqlite3.Connection, item_id: int) -> list[SpentPart]:
    return [_part(row) for row in connection.execute(f"{_SELECT} WHERE item_id = ? ORDER BY id", (item_id,))]


def by_item(connection: sqlite3.Connection) -> dict[int, list[SpentPart]]:
    """The parts of every row that has any, by row id. A book holds many more parts than rows and few writes touch them, so they are kept until
    this file writes one (`_note_write`) or another connection commits."""
    if not isinstance(connection, BookConnection) or connection.in_transaction:
        return _read_by_item(connection)
    state = (connection.spent_writes, connection.execute("PRAGMA data_version").fetchone()[0])
    if connection.spent is None or connection.spent[0] != state:
        connection.spent = (state, _read_by_item(connection))
    return {item_id: list(parts) for item_id, parts in connection.spent[1].items()}


def _read_by_item(connection: sqlite3.Connection) -> dict[int, list[SpentPart]]:
    found: dict[int, list[SpentPart]] = {}
    for row in connection.execute(f"{_SELECT} ORDER BY id"):
        found.setdefault(row["item_id"], []).append(_part(row))
    return found


def _note_write(connection: sqlite3.Connection) -> None:
    """The parts kept by `by_item` are no longer those of the table. A write that is rolled back only costs a read."""
    if isinstance(connection, BookConnection):
        connection.spent_writes += 1


def replace(connection: sqlite3.Connection, item_id: int, parts: Sequence[SpentPart]) -> None:
    _note_write(connection)
    connection.execute("DELETE FROM spent_parts WHERE item_id = ?", (item_id,))
    marks = ", ".join("?" for _ in _FIELDS)
    connection.executemany(f"INSERT INTO spent_parts (item_id, {', '.join(_FIELDS)}) VALUES (?, {marks})",
                           [(item_id, *(getattr(part, name) for name in _FIELDS)) for part in parts])


def provisional_items(connection: sqlite3.Connection) -> list[int]:
    """The rows that hold a provisional part."""
    return [row[0] for row in connection.execute("SELECT DISTINCT item_id FROM spent_parts WHERE provisional = 1")]


def date_assumed(connection: sqlite3.Connection, item_id: int, day: str, hour: int) -> None:
    """Give the assumed parts of a row the day `day` and the hour `hour` of it."""
    _note_write(connection)
    connection.execute("UPDATE spent_parts SET day = ?, hour = ? WHERE item_id = ? AND assumed = 1", (day, hour, item_id))
