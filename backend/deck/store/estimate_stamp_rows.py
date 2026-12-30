"""The stamps of the estimates, kept in columns of `items` that no `Item` holds: for each side, the account the % was
written for and the cost that made 1% of its window then; and, in one column more, that the past of a done row has been
looked at for its split by account. Reads and writes the columns only. Used by `service/`.
"""
from __future__ import annotations

import sqlite3

from backend.deck.rules.account_use import Stamp
from backend.deck.rules.spent_part import SIDES


def columns_of(side: str) -> tuple[str, str, str]:
    """The account column, the weight column and the provisional column of `side`."""
    return f"estimate_{side}_account", f"estimate_{side}_cost_per_pct", f"estimate_{side}_provisional"


def by_item(connection: sqlite3.Connection) -> dict[int, dict[str, Stamp]]:
    """The stamps of every row that has any: row id → side → stamp. A side with neither an account nor a weight has none."""
    names = ", ".join(name for side in SIDES for name in columns_of(side))
    found: dict[int, dict[str, Stamp]] = {}
    for row in connection.execute(f"SELECT id, {names} FROM items"):
        for side in SIDES:
            account, weight, provisional = (row[name] for name in columns_of(side))
            if account is not None or weight is not None:
                found.setdefault(row["id"], {})[side] = Stamp(account, weight, bool(provisional))
    return found


def split_rows(connection: sqlite3.Connection) -> set[int]:
    """The rows whose past has been looked at."""
    return {row[0] for row in connection.execute("SELECT id FROM items WHERE past_split = 1")}


def mark_past_split(connection: sqlite3.Connection, item_id: int) -> None:
    connection.execute("UPDATE items SET past_split = 1 WHERE id = ?", (item_id,))


def write(connection: sqlite3.Connection, item_id: int, side: str, stamp: Stamp | None) -> None:
    """Keep the stamp of one side of a row; None takes it off."""
    assignments = ", ".join(f"{column} = ?" for column in columns_of(side))
    values = (stamp.account, stamp.cost_per_pct, int(stamp.provisional)) if stamp else (None, None, 0)
    connection.execute(f"UPDATE items SET {assignments} WHERE id = ?", (*values, item_id))
