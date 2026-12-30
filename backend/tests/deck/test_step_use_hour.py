"""Step 29 of the tables: the assumed parts of a done row take the hour of the done, the amounts stay, the rows that still
hold an assumed % are looked at again, and the step changes nothing the second time."""
from __future__ import annotations

from backend.deck.store.migration_list import MIGRATIONS
from backend.deck.store.migration_steps import step_029_use_hour
from backend.deck.store.migrations import MigrationInputs
from backend.deck.store.deck_database import DeckDatabase
from backend.tests.deck.test_step_account_use import Table, book_before, read

import sqlite3

AMOUNTS = "SELECT item_id, side, account, machine, day, pct, cost_per_pct, hours, assumed, provisional FROM spent_parts ORDER BY id"
VERSION = step_029_use_hour.STEP.version


def test_the_hour_of_the_done_is_kept_and_the_rows_with_an_assumed_amount_are_looked_at_again(tmp_path) -> None:
    path = book_before(tmp_path)
    DeckDatabase.open(path, scale_source=Table, migrations_to_take=MIGRATIONS[:VERSION - 1]).close()
    connection = sqlite3.connect(path)
    connection.execute("UPDATE items SET past_split = 1")
    connection.execute("INSERT INTO spent_parts (item_id, side, account, machine, day, pct, assumed) VALUES (2, 'head', 'work', 'home', '2026-12-04', 1.0, 0)")
    connection.commit()
    connection.close()
    before = read(path, AMOUNTS)
    DeckDatabase.open(path, scale_source=Table).close()
    assert read(path, AMOUNTS) == before
    assert set(read(path, "SELECT item_id, hour FROM spent_parts")) == {(1, 5), (2, None)}  # 20:00 UTC is 5 in the morning in Japan
    assert read(path, "SELECT id, past_split FROM items ORDER BY id") == [(1, 0), (2, 1), (3, 1)]
    connection = sqlite3.connect(path)
    connection.execute("UPDATE items SET past_split = 1")
    step_029_use_hour.STEP.run(connection, MigrationInputs(Table))
    assert connection.execute("SELECT COUNT(*) FROM items WHERE past_split = 1").fetchone()[0] == 3
    connection.close()
