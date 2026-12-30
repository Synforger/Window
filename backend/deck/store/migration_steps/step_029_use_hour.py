"""Step 29 of the tables: what a row has used keeps the hour of its day (`spent_parts.hour`), since the window of an account
resets within a day. The assumed parts take the hour the record last moved their row into done, where that is on the day
they hold; the others are told by the day alone, as before. The done rows that still hold an assumed % are looked at once
more for their split by account (`doors/past_split.py`): a weight that had moved kept it from them. Running it again
changes nothing. Listed in `store/migration_list.py`.
"""
from __future__ import annotations

import sqlite3

from backend.deck.rules.dates import parse_time
from backend.deck.rules.spent_part import japan_day, japan_hour
from backend.deck.store.migrations import Migration, MigrationInputs


def _run(connection: sqlite3.Connection, inputs: MigrationInputs) -> None:
    if "hour" in {row[1] for row in connection.execute("PRAGMA table_info(spent_parts)")}:
        return
    connection.execute("ALTER TABLE spent_parts ADD COLUMN hour INTEGER")
    done_at = connection.execute(
        "SELECT item_id, MAX(at) FROM events WHERE kind = 'state_changed' AND json_extract(payload, '$.to') = 'done' "
        "GROUP BY item_id").fetchall()
    for item_id, at in done_at:
        moment = parse_time(at)
        if moment is not None:
            connection.execute("UPDATE spent_parts SET hour = ? WHERE item_id = ? AND assumed = 1 AND day = ?",
                               (japan_hour(moment), item_id, japan_day(moment)))
    connection.execute("UPDATE items SET past_split = 0 WHERE id IN "
                       "(SELECT item_id FROM spent_parts WHERE assumed = 1 AND pct IS NOT NULL)")


STEP = Migration(version=29, name="use_hour", run=_run)
