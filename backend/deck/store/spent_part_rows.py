"""Rows of `spent_parts`, what each row of the book has used, as `SpentPart` values: read the parts of one row or of all,
write the parts of a row in place of the ones it had. A hidden row's parts are read like any other. Reads and writes the
table only. Used by `service/`.
"""
from __future__ import annotations

import sqlite3
from typing import Sequence

from backend.deck.rules.spent_part import SpentPart

_FIELDS = ("side", "account", "machine", "day", "pct", "cost_per_pct", "hours", "assumed", "provisional", "hour")
_SELECT = f"SELECT item_id, {', '.join(_FIELDS)} FROM spent_parts"


def _part(row: sqlite3.Row) -> SpentPart:
    values = {name: row[name] for name in _FIELDS}
    values["assumed"], values["provisional"] = bool(values["assumed"]), bool(values["provisional"])
    return SpentPart(**values)


def of_item(connection: sqlite3.Connection, item_id: int) -> list[SpentPart]:
    return [_part(row) for row in connection.execute(f"{_SELECT} WHERE item_id = ? ORDER BY id", (item_id,))]


def by_item(connection: sqlite3.Connection) -> dict[int, list[SpentPart]]:
    """The parts of every row that has any, by row id."""
    found: dict[int, list[SpentPart]] = {}
    for row in connection.execute(f"{_SELECT} ORDER BY id"):
        found.setdefault(row["item_id"], []).append(_part(row))
    return found


def replace(connection: sqlite3.Connection, item_id: int, parts: Sequence[SpentPart]) -> None:
    connection.execute("DELETE FROM spent_parts WHERE item_id = ?", (item_id,))
    marks = ", ".join("?" for _ in _FIELDS)
    connection.executemany(f"INSERT INTO spent_parts (item_id, {', '.join(_FIELDS)}) VALUES (?, {marks})",
                           [(item_id, *(getattr(part, name) for name in _FIELDS)) for part in parts])


def provisional_items(connection: sqlite3.Connection) -> list[int]:
    """The rows that hold a provisional part."""
    return [row[0] for row in connection.execute("SELECT DISTINCT item_id FROM spent_parts WHERE provisional = 1")]


def date_assumed(connection: sqlite3.Connection, item_id: int, day: str, hour: int) -> None:
    """Give the assumed parts of a row the day `day` and the hour `hour` of it."""
    connection.execute("UPDATE spent_parts SET day = ?, hour = ? WHERE item_id = ? AND assumed = 1", (day, hour, item_id))
