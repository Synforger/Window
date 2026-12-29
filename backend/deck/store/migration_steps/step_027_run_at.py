"""Step 27 of the tables: the column `run_at` of `items`, the time the operator pressed run on the row (empty for a row not in the run). Only the run doors write it.
Listed in `store/migration_list.py`.
"""
from __future__ import annotations

from backend.deck.store.migrations import Migration

SCRIPT = """
ALTER TABLE items ADD COLUMN run_at TEXT;
"""

STEP = Migration(version=27, name="run_at", script=SCRIPT)
