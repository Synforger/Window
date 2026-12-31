"""The rows of a book are made into values once while the book stays as it is, and are read again as soon as it may have changed: after a write of the same connection,
a commit of another one, a change of the form tiers are written in; a row that reads as before keeps its value, also after a write that is rolled back, which leaves no trace."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from backend.deck.rules.party_form import PartyForm
from backend.deck.sample.ticking_clock import TickingClock
from backend.deck.doors import book_reader
from backend.deck.service import item_service, link_service, question_service, read_service
from backend.deck.store import item_rows, stray_standing_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import State
from backend.tests.deck import builders
from backend.tests.deck.builders import HUMAN, build_tree, tab


def _title(database: DeckDatabase, item_id: int) -> str:
    return next(row.title for row in read_service.list_items(database) if row.id == item_id)


def test_each_row_is_made_once_for_all_the_reads_of_a_book_that_did_not_change(database: DeckDatabase) -> None:
    build_tree(database)
    first, waits, again = read_service.list_items(database), read_service.list_for_waits(database), read_service.list_items(database)
    assert first and all(one is two is three for one, two, three in zip(first, waits, again, strict=True))


def test_a_write_is_seen_by_the_next_read(database: DeckDatabase) -> None:
    task = build_tree(database)["task"]
    read_service.list_items(database)
    item_service.update_item(database, HUMAN, task, {"title": "renamed"})
    assert _title(database, task) == "renamed"


def test_after_a_write_only_the_rows_it_changed_are_made_again(database: DeckDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    task = build_tree(database)["task"]
    before = {row.id: row for row in read_service.list_items(database)}
    made: list[int] = []
    original = item_rows.to_item

    def count(row, *args):
        made.append(row["id"])
        return original(row, *args)

    monkeypatch.setattr(item_rows, "to_item", count)
    item_service.update_item(database, HUMAN, task, {"title": "renamed"})
    after = read_service.list_items(database)
    # the write itself reads inside its transaction too: however often the book is read, only the row it changed is made again
    assert set(made) == {task}
    assert len(made) == 1
    assert all(row is before[row.id] for row in after if row.id != task)


def test_a_commit_of_another_connection_is_seen_by_the_next_read(tmp_path: Path) -> None:
    with DeckDatabase.open(tmp_path / "book.sqlite") as kept, DeckDatabase.open(tmp_path / "book.sqlite") as other:
        task = build_tree(kept)["task"]
        read_service.list_items(kept)
        item_service.update_item(other, HUMAN, task, {"title": "renamed elsewhere"})
        assert _title(kept, task) == "renamed elsewhere"


def test_a_write_that_is_rolled_back_leaves_nothing_behind(database: DeckDatabase) -> None:
    task = build_tree(database)["task"]
    before = _title(database, task)
    with pytest.raises(RuntimeError):
        with database.transaction() as connection:
            connection.execute("UPDATE items SET title = 'never kept' WHERE id = ?", (task,))
            assert next(row.title for row in item_rows.list_all(connection) if row.id == task) == "never kept"
            raise RuntimeError("give up")
    assert _title(database, task) == before


def test_a_list_handed_out_is_the_callers_own(database: DeckDatabase) -> None:
    build_tree(database)
    numbers = [row.id for row in read_service.list_items(database)]
    taken = read_service.list_items(database)
    taken.reverse()
    taken.pop()
    assert [row.id for row in read_service.list_items(database)] == numbers


def test_another_form_for_tiers_reads_the_rows_again(database: DeckDatabase) -> None:
    build_tree(database)
    before = read_service.list_items(database)
    database.use_parties(PartyForm({}, lambda agent, tier: None))
    assert all(old is not new for old, new in zip(before, read_service.list_items(database), strict=True))


def test_a_closed_row_put_out_of_sight_stays_in_the_waits_only(database: DeckDatabase) -> None:
    task = build_tree(database)["task"]
    item_service.move_state(database, HUMAN, task, State.CANCELLED, reason="not needed")
    read_service.list_items(database)
    stray_standing_rows.hide_rows(database, [task])
    assert task not in [row.id for row in read_service.list_items(database)]
    assert task in [row.id for row in read_service.list_for_waits(database)]


def _everything(database: DeckDatabase, goal: int) -> tuple:
    """Every row as a value, every row as the screen reads it, and what the goal adds up from the rows under it."""
    return read_service.list_items(database), book_reader.kept_rows(database, "personal"), read_service.totals_under(database, goal)


def test_no_read_after_a_write_says_anything_old(tmp_path: Path, isolated_state: Any) -> None:
    # the value of a row outlives the writes: what a book kept open says is held against what a book just opened says
    clock = TickingClock()
    path = tmp_path / "book.sqlite"
    with DeckDatabase.open(path, clock=clock) as kept, DeckDatabase.open(path, clock=clock) as other:
        ids = build_tree(kept)
        task, goal = ids["task"], ids["goal"]
        later = item_service.create_item(kept, tab("alpha"), builders.task(parent_id=ids["project"], title="later", **builders.ESTIMATES)).id
        link_service.add_link(kept, HUMAN, later, "depends", task)
        writes = {
            "the row written": lambda: item_service.update_item(kept, HUMAN, task, {"title": "renamed", "estimate_head_pct": 7.0}),
            "a question of the row, which is not in the table of rows": lambda: question_service.ask_item(
                kept, tab("alpha", "tab-alpha"), later, question="Which?", recommendation="A", candidates=["A", "B"], due="2026-12-20",
                **builders.asked_form(["A", "B"])),
            "its answer": lambda: question_service.answer_question(kept, HUMAN, later, "A"),
            "the row another waits for is closed": lambda: (item_service.move_state(kept, HUMAN, task, State.DOING),
                                                            item_service.move_state(kept, HUMAN, task, State.DONE, evidence="shipped")),
            "another process writes": lambda: item_service.update_item(other, HUMAN, ids["project"], {"title": "renamed elsewhere"}),
        }
        for name, write in writes.items():
            before = _everything(kept, goal)
            write()
            with DeckDatabase.open(path, clock=clock) as fresh:
                expected = _everything(fresh, goal)
            assert before != expected, name
            assert _everything(kept, goal) == expected, name
