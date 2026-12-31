"""Step 34 of the tables: `talks` says when the operator saw the answer of a talk (`seen_at`, null while they have not). The answers that are in a book already
count as seen, so that an old file does not come up with marks on rows the operator read long ago. Listed in `store/migration_list.py`.
"""
from __future__ import annotations

from backend.deck.store.migrations import Migration

SCRIPT = """
ALTER TABLE talks ADD COLUMN seen_at TEXT;
UPDATE talks SET seen_at = COALESCE(replied_at, sent_at) WHERE state = 'answered';
"""

STEP = Migration(version=34, name="talk_seen", script=SCRIPT)
