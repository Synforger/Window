"""Step 33 of the tables: the time a waiting row starts by itself. `items` takes the column `wait_until`, empty in every row made before. Listed in
`store/migration_list.py`.
"""
from __future__ import annotations

from backend.deck.store.migrations import Migration

SCRIPT = """
ALTER TABLE items ADD COLUMN wait_until TEXT;
"""

STEP = Migration(version=33, name="wait_until", script=SCRIPT)
