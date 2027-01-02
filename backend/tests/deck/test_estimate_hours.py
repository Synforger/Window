"""The hours of a task from what its tab reads and how far the readings of done tasks were off: the read is kept and corrected, a
reasoned value and the operator's stand, every open row is corrected again once a day from its read and never from itself."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Iterator

import pytest

from backend.deck.item import Item
from backend.deck.rules.dates import parse_time
from backend.deck.rules.estimate_hours import DoneHours, corrected
from backend.deck.rules.judged_text import judged_text
from backend.deck.rules.marks import marks_of
from backend.deck.sample.ticking_clock import TickingClock
from backend.deck.service import estimate_read_service, item_service, read_service
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.deck.vocabulary import EventKind, Mark, State
from backend.tests.deck.builders import HUMAN, goal, project, tab, task

PCT = dict(estimate_head_pct=1.0, estimate_children_pct=1.0)


class Clock(TickingClock):
    """A ticking clock a test may carry on by days."""

    def __init__(self) -> None:
        super().__init__()
        self.days = 0

    def __call__(self) -> datetime:
        return super().__call__() + timedelta(days=self.days)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def database(clock: Clock) -> Iterator[DeckDatabase]:
    with DeckDatabase.open(MEMORY_PATH, clock=clock) as opened:
        top = item_service.create_item(opened, HUMAN, goal())
        item_service.create_item(opened, HUMAN, project(parent_id=top.id))
        yield opened


def _done(database: DeckDatabase, count: int = 10, *, read: float = 1.0, actual: float = 0.4) -> None:
    _finish(database, [_made(database, read) for _ in range(count)], actual)


def _finish(database: DeckDatabase, rows: list[Item], actual: float = 0.4) -> None:
    for made in rows:
        writer = tab("alpha")
        item_service.record_actual(database, writer, made.id, head_pct=0.5, children_pct=0.5, hours=actual)
        item_service.start_item(database, writer, made.id, "session")
        item_service.move_state(database, writer, made.id, State.DONE, evidence="https://example.test/proof")


def _made(database: DeckDatabase, hours: float = 1.0, **fields: object) -> Item:
    return item_service.create_item(database, tab("alpha"), task(estimate_hours=hours, **PCT, **fields))


def _row(database: DeckDatabase, item_id: int) -> Item:
    return next(item for item in read_service.list_items(database) if item.id == item_id)


def _read_of(item: Item) -> float | None:
    return json.loads(item.estimate_read or "{}").get("hours")


def test_the_read_is_kept_and_the_row_takes_it_corrected(database: DeckDatabase) -> None:
    assert (_made(database).estimate_hours, _made(database).estimate_source) == (1.0, "records")
    _done(database)

    made = _made(database)

    # (3 × 1.0 + 10 × 0.4) ÷ (3 × 1.0 + 10 × 1.0)
    assert (made.estimate_hours, _read_of(made), made.estimate_source) == (0.54, 1.0, "records")
    assert json.loads(made.estimate_basis) == {"factor": 0.5385, "count": 10, "group": "hands_size", "first": 0.54}


def test_hours_with_a_reason_stand_and_the_read_is_kept(database: DeckDatabase) -> None:
    _done(database)

    made = _made(database, estimate_why="the whole tree has to be read")

    assert (made.estimate_hours, _read_of(made), made.estimate_source, made.estimate_why) == (1.0, 1.0, "tab", "the whole tree has to be read")


def test_a_corrected_value_sent_back_is_not_read_again(database: DeckDatabase) -> None:
    _done(database)
    made = _made(database)

    same = item_service.update_item(database, tab("alpha"), made.id, {"estimate_hours": made.estimate_hours}).item
    new = item_service.update_item(database, tab("alpha"), made.id, {"estimate_hours": 2.0}).item

    assert (same.estimate_hours, _read_of(same)) == (made.estimate_hours, 1.0)
    assert (_read_of(new), new.estimate_source) == (2.0, "records") and new.estimate_hours < 2.0


def test_the_operator_s_hours_are_not_moved(database: DeckDatabase, clock: Clock) -> None:
    made = _made(database)
    item_service.update_item(database, HUMAN, made.id, {"estimate_hours": 5.0})
    _done(database)
    clock.days += 1

    estimate_read_service.refresh(database)

    held = _row(database, made.id)
    assert (held.estimate_hours, held.estimate_source, _read_of(held)) == (5.0, "operator", None)


def test_every_open_row_is_corrected_once_a_day_with_no_line_and_no_new_time(database: DeckDatabase, clock: Clock) -> None:
    long_open = [_made(database) for _ in range(60)]
    clock.days += 10
    waiting, doing = _made(database), _made(database)
    item_service.start_item(database, tab("alpha"), doing.id, "session")
    _finish(database, long_open)
    held = {item_id: (_row(database, item_id).updated_at, len(read_service.events_of(database, item_id))) for item_id in (waiting.id, doing.id)}
    clock.days += 1

    assert estimate_read_service.refresh(database) > 0

    for item_id in held:
        row = _row(database, item_id)
        assert row.estimate_hours < 1.0 and _read_of(row) == 1.0
        assert (row.updated_at, len(read_service.events_of(database, item_id))) == held[item_id]
    above = _row(database, waiting.parent_id)
    assert above.estimate_hours == pytest.approx(sum(item.estimate_hours for item in read_service.list_items(database)
                                                     if item.parent_id == above.id))
    assert estimate_read_service.refresh(database) == 0


def test_a_row_from_before_is_sorted_by_who_wrote_it_last(database: DeckDatabase, clock: Clock) -> None:
    long_open = [_made(database) for _ in range(10)]
    clock.days += 10
    by_tab, by_operator = _made(database), _made(database)
    item_service.update_item(database, HUMAN, by_operator.id, {"estimate_hours": 3.0})
    with database.transaction() as connection:
        connection.execute("UPDATE items SET estimate_source = NULL, estimate_read = NULL, estimate_basis = NULL WHERE id IN (?, ?)",
                           (by_tab.id, by_operator.id))
    _finish(database, long_open)

    estimate_read_service.refresh(database)

    moved, kept = _row(database, by_tab.id), _row(database, by_operator.id)
    assert (moved.estimate_source, _read_of(moved)) == ("records", 1.0) and moved.estimate_hours < 1.0
    assert (kept.estimate_source, kept.estimate_hours) == ("operator", 3.0)
    lines = [event.payload for event in read_service.events_of(database, by_tab.id) if event.kind is EventKind.ESTIMATE_CHANGED]
    assert lines == [{"estimate_hours": {"from": 1.0, "to": moved.estimate_hours}, "auto": "records"}]


def test_too_few_of_its_kind_widens_and_too_few_at_all_leaves_the_read() -> None:
    def done(count: int, handed: bool, read: float, actual: float) -> list[DoneHours]:
        return [DoneHours(handed, read, actual, 100.0, "2026-12-01") for _ in range(count)]

    tasks = done(10, True, 1.0, 2.0) + done(10, False, 1.0, 3.0) + done(10, False, 3.0, 3.0)

    assert corrected(tasks, 1.0, True, 0).group == "hands_size"
    assert corrected(tasks, 3.0, True, 0).group == "hands"
    assert corrected(done(9, True, 1.0, 2.0) + done(9, False, 0.2, 0.2), 0.2, True, 0).group == "all"
    assert corrected(done(10, False, 1.0, 2.0) + done(9, True, 0.2, 0.2), 1.0, True, 0).group == "size"
    assert corrected(done(9, True, 1.0, 2.0), 1.0, True, 0) == corrected([], 1.0, True, 0)
    assert corrected([], 1.0, True, 0).hours == 1.0
    assert corrected(done(60, True, 1.0, 0.0), 0.01, True, 0).hours == 0.01
    assert corrected(tasks, 0.0, True, 0).hours == 0.0


def test_a_task_that_stayed_open_less_than_the_row_has_is_left_out() -> None:
    quick = [DoneHours(True, 1.0, 0.1, 10.0, "2026-12-01") for _ in range(10)]
    slow = [DoneHours(True, 1.0, 2.0, 1000.0, "2026-12-02") for _ in range(10)]

    assert corrected(slow + quick, 1.0, True, 0).count == 20
    assert corrected(slow + quick, 1.0, True, 500.0).hours == round((3 + 20) / 13, 2)


def test_shares_read_at_nothing_are_written_in_a_book_with_no_table(database: DeckDatabase) -> None:
    made = item_service.create_item(database, tab("alpha"), task(estimate_head_pct=0.0, estimate_children_pct=0.0, estimate_hours=1.0))

    assert (made.estimate_head_pct, made.estimate_children_pct) == (0.0, 0.0)


def test_the_size_mark_goes_by_the_read_and_the_reason_is_judged(database: DeckDatabase) -> None:
    _done(database, read=8.0, actual=0.5)
    made = _made(database, 8.0)
    now = parse_time(database.now())

    assert made.estimate_hours < 4.0
    assert Mark.SIZE_OFF_GUIDE not in marks_of(made, {made.id: made}, now.date(), now)
    assert "a wide change" in judged_text({"estimate_why": "a wide change"})
