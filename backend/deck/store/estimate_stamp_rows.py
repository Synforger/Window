"""The stamps of the estimates, kept in columns of `items` that no `Item` holds: for each side, the account the % was
written for and the cost that made 1% of its window then. Reads and writes the columns only. Used by `service/`.
"""
from __future__ import annotations

import sqlite3

from backend.deck.rules.account_use import Stamp
from backend.deck.rules.spent_part import SIDES


def columns_of(side: str) -> tuple[str, str]:
    """The account column and the weight column of `side`."""
    return f"estimate_{side}_account", f"estimate_{side}_cost_per_pct"


def by_item(connection: sqlite3.Connection) -> dict[int, dict[str, Stamp]]:
    """The stamps of every row that has any: row id → side → stamp. A side with neither an account nor a weight has none."""
    names = ", ".join(name for side in SIDES for name in columns_of(side))
    found: dict[int, dict[str, Stamp]] = {}
    for row in connection.execute(f"SELECT id, {names} FROM items"):
        for side in SIDES:
            account, weight = (row[name] for name in columns_of(side))
            if account is not None or weight is not None:
                found.setdefault(row["id"], {})[side] = Stamp(account, weight)
    return found


def write(connection: sqlite3.Connection, item_id: int, side: str, stamp: Stamp | None) -> None:
    """Keep the stamp of one side of a row; None takes it off."""
    account_column, weight_column = columns_of(side)
    connection.execute(f"UPDATE items SET {account_column} = ?, {weight_column} = ? WHERE id = ?",
                       (stamp.account if stamp else None, stamp.cost_per_pct if stamp else None, item_id))
