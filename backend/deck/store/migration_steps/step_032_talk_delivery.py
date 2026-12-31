"""Step 32 of the tables: a talk says how far its words got. `talks` takes the states `sending`, `failed` and `unsure` and the column `reason` (why
the words are not in the tab, or `kept`); the table is made again, since its check of the states cannot be changed in place, and its numbering goes
on where it was, so that a number taken back before is not given to a later talk. Listed in `store/migration_list.py`.
"""
from __future__ import annotations

from backend.deck.store.migrations import Migration

SCRIPT = """
CREATE TABLE talks_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items (id),
    words TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    via TEXT NOT NULL CHECK (via IN ('sheet', 'chat')),
    tab TEXT NOT NULL,
    tab_name TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL CHECK (state IN ('sending', 'waiting', 'answered', 'elsewhere', 'failed', 'unsure')),
    reply TEXT,
    replied_at TEXT,
    reason TEXT NOT NULL DEFAULT ''
);
INSERT INTO talks_new (id, item_id, words, sent_at, via, tab, tab_name, state, reply, replied_at)
    SELECT id, item_id, words, sent_at, via, tab, tab_name, state, reply, replied_at FROM talks;
INSERT INTO sqlite_sequence (name, seq)
    SELECT 'talks_new', 0 WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'talks_new');
UPDATE sqlite_sequence SET seq = MAX(seq, COALESCE((SELECT seq FROM sqlite_sequence WHERE name = 'talks'), 0)) WHERE name = 'talks_new';
DROP TABLE talks;
ALTER TABLE talks_new RENAME TO talks;
CREATE INDEX talks_of_item ON talks (item_id, id);
"""

STEP = Migration(version=32, name="talk_delivery", script=SCRIPT)
