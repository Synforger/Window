"""Step 28 of the tables: a book of the version before opens with its rows, its record and its actuals as they were, each
estimate stamped with the account and weight of the table it was opened with and each actual turned into an assumed part,
once however many times the step runs, and stopped with nothing written where there are values and no table was given."""
from __future__ import annotations

import sqlite3

import pytest

from backend.deck.store.deck_database import DeckDatabase
from backend.deck.store.migration_list import MIGRATIONS
from backend.deck.store.migration_steps import step_028_account_use
from backend.deck.store.migrations import MigrationInputs, MigrationStopped, current_version
from backend.deck.store.scale import RowScales, Scale

NOW = "2026-12-01T00:00:00+00:00"
DONE_AT = "2026-12-03T20:00:00+00:00"  # the 4th in Japan
BEFORE = next(step.version for step in MIGRATIONS if step.name == "account_use") - 1
KEPT = "id, level, state, estimate_head_pct, estimate_children_pct, actual_head_pct, actual_children_pct, actual_hours, updated_at"


class Table:
    def scales_of(self, holder: str | None) -> RowScales:
        work = holder == "agent_a:tiers/company"
        return RowScales(Scale("work" if work else "personal", 24.0 if work else 56.0), Scale("personal", 56.0), "home")


def book_before(tmp_path) -> str:
    path = str(tmp_path / "deck.sqlite")
    DeckDatabase.open(path, migrations_to_take=MIGRATIONS[:BEFORE]).close()
    connection = sqlite3.connect(path)
    rows = [{"assignee": "agent_a:tiers/company", "state": "done", "estimate_head_pct": 1.0, "actual_head_pct": 0.5,
             "actual_children_pct": 0.25, "actual_hours": 2.0},
            {"assignee": "agent_a:tiers/AP", "state": "doing", "estimate_head_pct": 2.0, "estimate_children_pct": 3.0},
            {"assignee": "agent_a:tiers/AP", "state": "todo"}]
    for row in rows:
        values = {"level": "task", "title": "row", "created_at": NOW, "updated_at": NOW, **row}
        connection.execute(f"INSERT INTO items ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})", list(values.values()))
    connection.execute("INSERT INTO events (item_id, at, writer_kind, writer_id, kind, payload) VALUES (1, ?, 'tab', 't', 'state_changed', ?)",
                       (DONE_AT, '{"from": "doing", "to": "done"}'))
    connection.commit()
    connection.close()
    return path


def read(path: str, sql: str) -> list[tuple]:
    connection = sqlite3.connect(path)
    found = connection.execute(sql).fetchall()
    connection.close()
    return found


def test_the_rows_the_record_and_the_actuals_stay_and_the_accounts_are_filled_from_the_table(tmp_path) -> None:
    path = book_before(tmp_path)
    before = (read(path, f"SELECT {KEPT} FROM items ORDER BY id"), read(path, "SELECT * FROM events"))
    DeckDatabase.open(path, scale_source=Table).close()
    assert (read(path, f"SELECT {KEPT} FROM items ORDER BY id"), read(path, "SELECT * FROM events")) == before
    assert read(path, "SELECT estimate_head_account, estimate_head_cost_per_pct, estimate_children_account FROM items ORDER BY id") == [
        ("work", 24.0, None), ("personal", 56.0, "personal"), (None, None, None)]
    assert read(path, "SELECT item_id, side, account, machine, day, pct, cost_per_pct, hours, assumed, provisional FROM spent_parts ORDER BY id") == [
        (1, "head", "work", "home", "2026-12-04", 0.5, 24.0, 2.0, 1, 1),
        (1, "children", "personal", "home", "2026-12-04", 0.25, 56.0, None, 1, 1)]
    assert read(path, "SELECT estimate_head_provisional, past_split FROM items ORDER BY id") == [(1, 0), (1, 0), (0, 0)]


def test_running_the_step_again_changes_nothing(tmp_path) -> None:
    path = book_before(tmp_path)
    DeckDatabase.open(path, scale_source=Table).close()
    once = (read(path, "SELECT * FROM items ORDER BY id"), read(path, "SELECT * FROM spent_parts ORDER BY id"))
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    step_028_account_use.STEP.run(connection, MigrationInputs(Table))
    connection.commit()
    connection.close()
    assert (read(path, "SELECT * FROM items ORDER BY id"), read(path, "SELECT * FROM spent_parts ORDER BY id")) == once


def test_a_book_with_values_and_no_table_is_stopped_with_nothing_written(tmp_path) -> None:
    path = book_before(tmp_path)
    with pytest.raises(MigrationStopped):
        DeckDatabase.open(path)
    connection = sqlite3.connect(path)
    assert current_version(connection) == BEFORE
    assert not connection.execute("SELECT name FROM sqlite_master WHERE name = 'spent_parts'").fetchall()
    connection.close()
