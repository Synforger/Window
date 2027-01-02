"""Step 35 of the tables: where the hours of a row came from (`items.estimate_source`, `estimate_why`, `estimate_read` and `estimate_basis`). The rows that are there
say none: they were written before it was kept. Running it again changes nothing. Listed in `store/migration_list.py`.
"""
from __future__ import annotations

import sqlite3

from backend.deck.store.migrations import Migration, MigrationInputs

_COLUMNS = ("estimate_source", "estimate_why", "estimate_read", "estimate_basis")


def _run(connection: sqlite3.Connection, inputs: MigrationInputs) -> None:
    present = {row[1] for row in connection.execute("PRAGMA table_info(items)")}
    for name in _COLUMNS:
        if name not in present:
            connection.execute(f"ALTER TABLE items ADD COLUMN {name} TEXT")


STEP = Migration(version=35, name="estimate_source", run=_run)
