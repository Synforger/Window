"""Step 30 of the tables: the column `hold_reason` of `items`, why a row the operator asked for is held back. Rows that are there have none, and are asked for one
by their next write that holds them. Running it again changes nothing. Listed in `store/migration_list.py`.
"""
from __future__ import annotations

import sqlite3

from backend.deck.store.migrations import Migration, MigrationInputs


def _run(connection: sqlite3.Connection, inputs: MigrationInputs) -> None:
    if "hold_reason" not in {row[1] for row in connection.execute("PRAGMA table_info(items)")}:
        connection.execute("ALTER TABLE items ADD COLUMN hold_reason TEXT")


STEP = Migration(version=30, name="hold_reason", run=_run)
