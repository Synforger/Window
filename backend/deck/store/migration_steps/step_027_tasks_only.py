"""Step 27 of the tables: two columns of `items`. `no_depends` says that the writer of a row declared that nothing is needed first (a row with no
`depends` line and no such declaration has not said it yet); `run_at` is the time the operator set the row running (empty for a row that is not
running). A row made before the step holds neither. Listed in `store/migration_list.py`.
"""
from __future__ import annotations

from backend.deck.store.migrations import Migration

SCRIPT = """
ALTER TABLE items ADD COLUMN no_depends INTEGER NOT NULL DEFAULT 0;
ALTER TABLE items ADD COLUMN run_at TEXT;
"""

STEP = Migration(version=27, name="tasks_only", script=SCRIPT)
