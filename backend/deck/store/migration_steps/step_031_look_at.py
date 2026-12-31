"""Step 31 of the tables: the column `look_at` of `items`, what the operator opens to see what a row is about (a plan, a page), a list of `<title>: <path or URL>`
kept as JSON like `candidates`. Rows that are there have none. Running it again changes nothing. Listed in `store/migration_list.py`.
"""
from __future__ import annotations

import sqlite3

from backend.deck.store.migrations import Migration, MigrationInputs


def _run(connection: sqlite3.Connection, inputs: MigrationInputs) -> None:
    if "look_at" not in {row[1] for row in connection.execute("PRAGMA table_info(items)")}:
        connection.execute("ALTER TABLE items ADD COLUMN look_at TEXT NOT NULL DEFAULT '[]'")


STEP = Migration(version=31, name="look_at", run=_run)
