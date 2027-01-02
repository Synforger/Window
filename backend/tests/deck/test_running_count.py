"""The count of the rows at work and the split of the past: a row at work holds what it has used so far without a line in
its record, each count takes the place of the last one, a machine that does not answer leaves what it counted before, the
done takes the last value, and the assumed parts of a past row are shared out by account and day with the totals as they
were."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.deck.doors import actual_fill, actual_peer, past_split, running_count
from backend.deck.doors.yardstick import Yardstick
from backend.deck.rules.actual_counted import ActualCounted
from backend.deck.rules.spent_part import SpentPart
from backend.deck.service import item_service, read_service
from backend.deck.store import event_log, spent_part_rows
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.deck.vocabulary import State
from backend.tests.deck.builders import tab
from backend.tests.deck.test_spent_by_account import (  # noqa: F401 (the fixture `machine`)
    ALPHA, DOLLAR, done, iso, machine, parts, started,
)
from backend.usage import record_cost


@pytest.fixture
def book(machine):  # noqa: F811
    with DeckDatabase.open(MEMORY_PATH, scale_source=Yardstick.read) as opened:
        yield opened


def head_pct(database: DeckDatabase, row: int) -> list[tuple]:
    """(account, %, assumed) of the head's side, the parts of one account's days and hours added up."""
    found: dict[tuple, float] = {}
    for side, account, _day, pct, _hours, assumed in parts(database, row):
        if side == "head" and pct is not None:
            found[(account, assumed)] = found.get((account, assumed), 0.0) + pct
    return [(account, pct, assumed) for (account, assumed), pct in found.items()]


def test_each_count_of_a_row_at_work_takes_the_place_of_the_last_and_writes_no_line(machine, book) -> None:  # noqa: F811
    row = started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR), (65, DOLLAR)])
    lines = read_service.events_of(book, row)
    assert running_count.count_book(book, at=iso(50)) == (1, 1)
    assert head_pct(book, row) == [("personal", 0.5, False)]
    assert running_count.count_book(book, at=iso(50))[1] == 0
    assert running_count.count_book(book, at=iso(70))[1] == 1
    assert head_pct(book, row) == [("personal", 1.0, False)]
    assert read_service.events_of(book, row) == lines and read_service.get_item(book, row).actual_head_pct is None
    item = done(book, row)
    assert item.actual_head_pct == 0.5 and head_pct(book, row) == [("personal", 0.5, False)]


def test_a_machine_that_does_not_answer_leaves_what_it_counted_before(machine, book, monkeypatch) -> None:  # noqa: F811
    row = started(book)
    item_service.start_item(book, tab("alpha", "home:tab-far"), row, "sess-far", at=iso(20))
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    there = ActualCounted({"actual_head_pct": 3.0, "actual_children_pct": 0.0, "actual_hours": 1.0},
                          parts=[SpentPart("head", "work", "its-own-name", "2026-12-13", pct=3.0, cost_per_pct=1.0)])
    monkeypatch.setattr(actual_peer, "ask", lambda name, spans, holder: replace(there, parts=list(there.parts)))
    running_count.count_book(book, at=iso(50))
    assert head_pct(book, row) == [("personal", 0.5, False), ("work", 3.0, False)]
    monkeypatch.setattr(actual_peer, "ask", lambda name, spans, holder: ActualCounted(blocked=f"machine_unreachable:{name}"))
    machine.record("personal", "sess-a2", [(10, DOLLAR)])
    running_count.count_book(book, at=iso(50))
    assert head_pct(book, row) == [("personal", 1.0, False), ("work", 3.0, False)]


def test_a_value_given_by_hand_is_not_counted_over(machine, book) -> None:  # noqa: F811
    row = started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    item_service.record_actual(book, ALPHA, row, head_pct=9.0)
    running_count.count_book(book, at=iso(50))
    assert head_pct(book, row) == [("personal", 9.0, True)]


def test_the_timer_looks_in_the_books_kept_here(machine, book, monkeypatch) -> None:  # noqa: F811
    row = started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    declared = SimpleNamespace(books=[SimpleNamespace(database_file=Path(__file__), name="personal")])
    monkeypatch.setattr(running_count, "read_declarations", lambda: declared)
    monkeypatch.setattr(running_count, "database_of", lambda declaration: book)
    assert asyncio.run(running_count.look_in_books()) == 1
    assert head_pct(book, row) == [("personal", 0.5, False)]


def as_before_the_version(database: DeckDatabase, row: int, pct: float) -> None:
    """The row as step 28 leaves a done row of the version before: one assumed part on the account of the table."""
    with database.transaction() as connection:
        spent_part_rows.replace(connection, row, [SpentPart("head", "personal", "office", "2026-12-13", pct=pct,
                                                            cost_per_pct=2.0, assumed=True)])


def done_on_two_accounts(machine, book) -> int:  # noqa: F811
    row = started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    machine.record("work", "sess-b", [(15, DOLLAR)])
    done(book, row)
    as_before_the_version(book, row, 1.0)
    return row


def split(monkeypatch, book: DeckDatabase) -> int:
    declared = SimpleNamespace(books=[SimpleNamespace(database_file=Path(__file__), name="personal")])
    monkeypatch.setattr(past_split, "read_declarations", lambda: declared)
    monkeypatch.setattr(past_split, "database_of", lambda declaration: book)
    return asyncio.run(past_split.split_in_books(pause_sec=0))


def test_the_past_is_shared_out_by_account_with_the_total_as_it_was_and_looked_at_once(machine, book, monkeypatch) -> None:  # noqa: F811
    row = done_on_two_accounts(machine, book)
    assert split(monkeypatch, book) == 1
    assert head_pct(book, row) == [("personal", 0.5, False), ("work", 1.0, False)]
    found = read_service.spent_parts_of_all(book)[row]
    assert sum(part.pct * part.cost_per_pct for part in found if part.side == "head" and part.pct) == 1.0 * 2.0
    assert read_service.get_item(book, row).actual_head_pct == 1.0
    as_before_the_version(book, row, 1.0)
    assert split(monkeypatch, book) == 0


def test_a_past_row_with_a_record_that_is_gone_or_a_value_written_by_hand_stays_assumed(machine, book, monkeypatch) -> None:  # noqa: F811
    gone = done_on_two_accounts(machine, book)
    (machine.folder / "work" / "projects" / "-work" / "sess-b.jsonl").unlink()
    assert split(monkeypatch, book) == 0
    assert head_pct(book, gone) == [("personal", 1.0, True)]
    item_service.move_state(book, ALPHA, gone, State.DOING)
    item_service.record_actual(book, ALPHA, gone, head_pct=4.0)
    assert past_split.rows_to_split(book) == []


def test_a_machine_that_does_not_answer_is_asked_once_in_a_look(machine, book, monkeypatch) -> None:  # noqa: F811
    asked: list[str] = []

    def away(name, spans, holder):
        asked.append(name)
        return actual_peer.unreachable(name)

    monkeypatch.setattr(actual_peer, "ask", away)
    for row in (started(book), started(book)):
        item_service.start_item(book, tab("alpha", "home:tab-far"), row, "sess-far", at=iso(20))
    assert running_count.count_book(book, at=iso(50))[0] == 2 and asked == ["home"]
    running_count.count_book(book, at=iso(50))
    assert asked == ["home", "home"]


def calls_of(monkeypatch, holder: object, name: str) -> list[tuple]:
    """The arguments of every call of `holder.name` from here on."""
    calls: list[tuple] = []
    inner = getattr(holder, name)

    def spy(*args, **kwargs):
        calls.append(args)
        return inner(*args, **kwargs)

    monkeypatch.setattr(holder, name, spy)
    return calls


def test_one_look_reads_the_record_of_the_book_once_and_writes_the_book_at_most_once(machine, book, monkeypatch) -> None:  # noqa: F811
    rows = [started(book), started(book)]
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    reads = calls_of(monkeypatch, event_log, "read")
    writes = calls_of(monkeypatch, book, "transaction")
    assert running_count.count_book(book, at=iso(50)) == (2, 2)
    assert [args[1:] for args in reads] == [(None,)] and len(writes) == 1
    assert [head_pct(book, row) for row in rows] == [[("personal", 0.25, False)]] * 2
    reads.clear()
    writes.clear()
    assert running_count.count_book(book, at=iso(50)) == (2, 0)
    assert len(reads) == 1 and writes == []


def test_one_look_reads_an_answer_of_a_record_and_the_notes_of_the_tabs_once_and_the_next_only_what_was_added(machine, book, monkeypatch) -> None:  # noqa: F811
    started(book)
    started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    opened = calls_of(monkeypatch, Path, "open")
    answers = calls_of(monkeypatch, record_cost, "answer_of_row")
    assert running_count.count_book(book, at=iso(50)) == (2, 2)
    assert (len(answers), [args[0].name for args in opened].count("tab_records.jsonl")) == (1, 1)
    machine.record("personal", "sess-a", [(5, DOLLAR), (15, DOLLAR)])
    assert running_count.count_book(book, at=iso(50)) == (2, 2)
    assert len(answers) == 2


def test_one_look_reads_the_table_of_accounts_once(machine, book, monkeypatch) -> None:  # noqa: F811
    """Both the count of this machine and the stand-in parts of the other one weigh by it."""
    for row in (started(book), started(book)):
        item_service.start_item(book, tab("alpha", "home:tab-far"), row, "sess-far", at=iso(20))
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    told_without_parts = ActualCounted({"actual_head_pct": 3.0, "actual_children_pct": 0.0, "actual_hours": 1.0})
    monkeypatch.setattr(actual_peer, "ask", lambda name, spans, holder: replace(told_without_parts))
    reads = calls_of(monkeypatch, Yardstick, "read")
    assert running_count.count_book(book, at=iso(50)) == (2, 2)
    assert len(reads) == 1


def test_a_row_done_or_given_a_value_while_the_look_counts_is_not_written_over(machine, book, monkeypatch) -> None:  # noqa: F811
    first, second = started(book), started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR), (65, DOLLAR)])
    counting = actual_fill.count_by_machine
    seen: list[list] = []
    left: list[list] = []

    def count_while_the_rows_move(*args, **kwargs):
        found = counting(*args, **kwargs)
        seen.append(found)
        if len(seen) == 2:  # the first row is counted and not yet written
            done(book, first)
            left.append(parts(book, first))
            item_service.record_actual(book, ALPHA, second, head_pct=9.0)
        return found

    monkeypatch.setattr(actual_fill, "count_by_machine", count_while_the_rows_move)
    running_count.count_book(book, at=iso(70))
    assert parts(book, first) == left[0]
    assert head_pct(book, second) == [("personal", 9.0, True)]


@pytest.mark.parametrize(("held", "shared"), [(1.0, True), (1.5, False)])
def test_a_past_row_that_lacks_a_record_is_shared_out_only_where_the_count_still_comes_to_what_it_holds(
        machine, book, monkeypatch, held, shared) -> None:  # noqa: F811
    row = done_on_two_accounts(machine, book)
    counted = ActualCounted({"actual_head_pct": 1.0, "actual_children_pct": 0.0, "actual_hours": 0.0}, missing=True,
                            parts=[SpentPart("head", "work", "office", "2026-12-13", pct=2.0, cost_per_pct=1.0)])
    monkeypatch.setattr(past_split.actual_fill, "count_by_machine", lambda spans, holder, away=None: [(None, counted)])
    with book.transaction() as writing:
        writing.execute("UPDATE items SET actual_head_pct = ? WHERE id = ?", (held, row))
    as_before_the_version(book, row, held)
    assert past_split.split_row(book, row, ["actual_head_pct"]) is shared
    assert head_pct(book, row) == ([("work", 2.0, False)] if shared else [("personal", held, True)])


def test_a_weight_of_the_window_that_moved_does_not_make_the_same_work_another_amount(machine, book, monkeypatch) -> None:  # noqa: F811
    """The row holds 1.0% of a window weighed at 4; the same cost is 2.0% of it at the weight of now, and the hours are the same."""
    row = done_on_two_accounts(machine, book)
    counted = ActualCounted({"actual_head_pct": 2.0, "actual_children_pct": 0.0, "actual_hours": 1.5}, missing=True,
                            parts=[SpentPart("head", "work", "office", "2026-12-13", pct=4.0, cost_per_pct=1.0),
                                   SpentPart("head", "work", "office", "2026-12-13", hours=1.5)])
    monkeypatch.setattr(past_split.actual_fill, "count_by_machine", lambda spans, holder, away=None: [(None, counted)])
    with book.transaction() as writing:
        writing.execute("UPDATE items SET actual_head_pct = 1.0, actual_hours = 1.5 WHERE id = ?", (row,))
    as_before_the_version(book, row, 1.0)
    assert past_split.split_row(book, row, ["actual_head_pct"]) is True
    assert head_pct(book, row) == [("work", 2.0, False)]


@pytest.mark.parametrize(("hours", "children", "shared"), [(1.5, 6.0, True), (1.5, 9.0, False), (3.0, 6.0, False)])
def test_the_childrens_amount_is_the_same_work_only_where_it_moved_as_the_heads_did(
        machine, book, monkeypatch, hours, children, shared) -> None:  # noqa: F811
    row = done_on_two_accounts(machine, book)
    counted = ActualCounted({"actual_head_pct": 2.0, "actual_children_pct": children, "actual_hours": hours}, missing=True,
                            parts=[SpentPart("children", "work", "office", "2026-12-13", pct=children, cost_per_pct=2.0)])
    monkeypatch.setattr(past_split.actual_fill, "count_by_machine", lambda spans, holder, away=None: [(None, counted)])
    with book.transaction() as writing:
        writing.execute("UPDATE items SET actual_head_pct = 1.0, actual_children_pct = 3.0, actual_hours = 1.5 WHERE id = ?", (row,))
        spent_part_rows.replace(writing, row, [SpentPart("children", "personal", "office", "2026-12-13", pct=3.0,
                                                         cost_per_pct=2.0, assumed=True)])
    assert past_split.split_row(book, row, ["actual_children_pct"]) is shared
    assert [(part[1], part[3], part[5]) for part in parts(book, row)] == [("work", 3.0, False) if shared else ("personal", 3.0, True)]
