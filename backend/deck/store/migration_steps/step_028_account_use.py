"""Step 28 of the tables: what a row has used is kept by account and day (the table `spent_parts`), and an estimate keeps
the account it was written for and the cost that made 1% of its window then (two columns of `items` for each side). The
rows already there are filled by the table of accounts and the yardstick of the machine that opens the file: an estimate
is stamped with the accounts of the tier that holds its row, and the actuals become one assumed part for each side, on
the day the record moved the row into done (the day it was last written for a row that is not done). What it fills is
marked provisional: the table of the other machine may be the one that speaks for a row
(`service/spent_service.py` settles it once that table has been received). `items` itself and
the record are not changed. A file with no % to fill needs no yardstick; one with some, opened by a caller that gave
none, is stopped with nothing written. Running it again changes nothing. Listed in `store/migration_list.py`.
"""
from __future__ import annotations

import sqlite3

from backend.deck.item import Item
from backend.deck.rules.dates import parse_time
from backend.deck.rules.outlook_window import holder_of
from backend.deck.rules.spent_part import CHILDREN, HEAD, japan_day
from backend.deck.store.migrations import Migration, MigrationInputs, MigrationStopped
from backend.deck.store.scale import ScaleSource

_TABLE = """
CREATE TABLE IF NOT EXISTS spent_parts (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    side TEXT NOT NULL CHECK (side IN ('head', 'children')),
    account TEXT,
    machine TEXT NOT NULL,
    day TEXT NOT NULL,
    pct REAL,
    cost_per_pct REAL,
    hours REAL,
    assumed INTEGER NOT NULL DEFAULT 0,
    provisional INTEGER NOT NULL DEFAULT 0
)
"""
_INDEX = "CREATE INDEX IF NOT EXISTS spent_parts_of_item ON spent_parts (item_id)"
_COLUMNS = {"estimate_head_account": "TEXT", "estimate_head_cost_per_pct": "REAL",
            "estimate_head_provisional": "INTEGER NOT NULL DEFAULT 0", "estimate_children_account": "TEXT",
            "estimate_children_cost_per_pct": "REAL", "estimate_children_provisional": "INTEGER NOT NULL DEFAULT 0",
            # 1 once the past of a done row has been looked at for its split by account (`doors/past_split.py`)
            "past_split": "INTEGER NOT NULL DEFAULT 0"}


def _run(connection: sqlite3.Connection, inputs: MigrationInputs) -> None:
    connection.execute(_TABLE)
    connection.execute(_INDEX)
    present = {row[1] for row in connection.execute("PRAGMA table_info(items)")}
    for name, kind in _COLUMNS.items():
        if name not in present:
            connection.execute(f"ALTER TABLE items ADD COLUMN {name} {kind}")
    _fill(connection, inputs)


def _fill(connection: sqlite3.Connection, inputs: MigrationInputs) -> None:
    rows = connection.execute(
        "SELECT id, parent_id, owner, assignee, updated_at, estimate_head_pct, estimate_children_pct, actual_head_pct, "
        "actual_children_pct, actual_hours, estimate_head_account, estimate_children_account FROM items").fetchall()
    parted = {row[0] for row in connection.execute("SELECT DISTINCT item_id FROM spent_parts")}
    unstamped = [row for row in rows if any(row[f"estimate_{side}_pct"] is not None and row[f"estimate_{side}_account"] is None
                                            for side in (HEAD, CHILDREN))]
    unparted = [row for row in rows if row["id"] not in parted
                and any(row[name] is not None for name in ("actual_head_pct", "actual_children_pct", "actual_hours"))]
    if not unstamped and not unparted:
        return
    if inputs.scale_source is None:
        raise MigrationStopped("the accounts of the rows cannot be told without the table and the yardstick, and whoever "
                               "opened the file gave none (step 28 stopped, nothing was written)")
    source = inputs.scale_source()
    by_id = {row["id"]: Item(id=row["id"], parent_id=row["parent_id"], owner=row["owner"], assignee=row["assignee"])
             for row in rows}
    _stamp(connection, unstamped, by_id, source)
    _part(connection, unparted, by_id, source)


def _stamp(connection: sqlite3.Connection, rows: list[sqlite3.Row], by_id: dict[int, Item], source: ScaleSource) -> None:
    for row in rows:
        scales = source.scales_of(holder_of(by_id[row["id"]], by_id))
        for side, scale in ((HEAD, scales.head), (CHILDREN, scales.children)):
            if row[f"estimate_{side}_pct"] is not None and row[f"estimate_{side}_account"] is None:
                connection.execute(f"UPDATE items SET estimate_{side}_account = ?, estimate_{side}_cost_per_pct = ?, "
                                   f"estimate_{side}_provisional = 1 WHERE id = ?", (scale.account, scale.cost_per_pct, row["id"]))


def _part(connection: sqlite3.Connection, rows: list[sqlite3.Row], by_id: dict[int, Item], source: ScaleSource) -> None:
    done_at = {row[0]: row[1] for row in connection.execute(
        "SELECT item_id, MAX(at) FROM events WHERE kind = 'state_changed' AND json_extract(payload, '$.to') = 'done' "
        "GROUP BY item_id")}
    for row in rows:
        scales = source.scales_of(holder_of(by_id[row["id"]], by_id))
        day = japan_day(parse_time(done_at.get(row["id"]) or row["updated_at"]))
        for side, scale, pct, hours in ((HEAD, scales.head, row["actual_head_pct"], row["actual_hours"]),
                                        (CHILDREN, scales.children, row["actual_children_pct"], None)):
            if pct is None and hours is None:
                continue
            connection.execute(
                "INSERT INTO spent_parts (item_id, side, account, machine, day, pct, cost_per_pct, hours, assumed, provisional) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1)",
                (row["id"], side, scale.account, scales.machine, day, pct, scale.cost_per_pct if pct is not None else None, hours))


STEP = Migration(version=28, name="account_use", run=_run)
