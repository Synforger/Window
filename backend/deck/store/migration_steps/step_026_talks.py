"""Step 26 of the tables: `talks`, the sentences of the operator's about a row and the answer of the tab each was given to (`deck/talk.py`).
Listed in `store/migration_list.py`.
"""
from __future__ import annotations

from backend.deck.store.migrations import Migration

SCRIPT = """
CREATE TABLE talks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items (id),
    words TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    via TEXT NOT NULL CHECK (via IN ('sheet', 'chat')),
    tab TEXT NOT NULL,
    tab_name TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL CHECK (state IN ('waiting', 'answered', 'elsewhere')),
    reply TEXT,
    replied_at TEXT
);
CREATE INDEX talks_of_item ON talks (item_id, id);
"""

STEP = Migration(version=26, name="talks", script=SCRIPT)
