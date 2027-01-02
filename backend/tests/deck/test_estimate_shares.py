"""The two shares of a task from what its tab reads and how far the readings of done tasks were off: each side by itself, as weights
so that accounts whose windows differ are added alike, tried again where an account cannot be weighed, and once for a row whose hours
alone were corrected."""
from __future__ import annotations

import json
from typing import Iterator

import pytest

from backend.deck.item import Item
from backend.deck.service import estimate_read_service, item_service, read_service
from backend.deck.store import item_rows
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.deck.store.scale import RowScales, Scale
from backend.deck.vocabulary import EventKind, State
from backend.tests.deck.builders import HUMAN, goal, project, tab, task
from backend.tests.deck.test_estimate_hours import Clock


class Scales:
    """The head runs on one account and the children on another; a test may change the accounts and what 1% of them costs."""

    def __init__(self) -> None:
        self.head = "first"
        self.costs: dict[str, float | None] = {"first": 10.0, "second": 5.0, "child": 20.0}

    def scales_of(self, holder: str | None, writer: str | None = None) -> RowScales:
        return RowScales(Scale(self.head, self.costs[self.head]), Scale("child", self.costs["child"]))

    def machine_of(self, writer: str | None) -> str | None:
        return None

    def weight_of(self, account: str) -> float | None:
        return self.costs.get(account)


@pytest.fixture
def scales() -> Scales:
    return Scales()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def database(scales: Scales, clock: Clock) -> Iterator[DeckDatabase]:
    with DeckDatabase.open(MEMORY_PATH, clock=clock, scale_source=lambda: scales) as opened:
        top = item_service.create_item(opened, HUMAN, goal())
        item_service.create_item(opened, HUMAN, project(parent_id=top.id))
        yield opened


def _made(database: DeckDatabase, head: float = 1.0, children: float = 2.0, hours: float = 1.0, **fields: object) -> Item:
    return item_service.create_item(database, tab("alpha"), task(estimate_head_pct=head, estimate_children_pct=children,
                                                                 estimate_hours=hours, **fields))


def _done(database: DeckDatabase, count: int = 10) -> None:
    """Tasks read at 1% head, 2% children and an hour that used 0.5%, 0.5% and half an hour."""
    _finish(database, [_made(database) for _ in range(count)])


def _finish(database: DeckDatabase, rows: list[Item]) -> None:
    for made in rows:
        writer = tab("alpha")
        item_service.record_actual(database, writer, made.id, head_pct=0.5, children_pct=0.5, hours=0.5)
        item_service.start_item(database, writer, made.id, "session")
        item_service.move_state(database, writer, made.id, State.DONE, evidence="https://example.test/proof")


def _row(database: DeckDatabase, item_id: int) -> Item:
    return next(item for item in read_service.list_items(database) if item.id == item_id)


def _values(item: Item) -> tuple[float | None, ...]:
    return item.estimate_head_pct, item.estimate_children_pct, item.estimate_hours


def test_each_side_takes_its_own_factor_and_a_side_read_at_nothing_stays_nothing(database: DeckDatabase) -> None:
    _done(database)

    made, alone = _made(database), _made(database, children=0.0)

    # head (10×10 + 10×5) ÷ (10×10 + 10×10), children (10×40 + 10×10) ÷ (10×40 + 10×40), as weights
    assert _values(made)[:2] == (0.75, 1.25)
    assert alone.estimate_children_pct == 0.0
    assert json.loads(made.estimate_read)["head"] == {"pct": 1.0, "cost": 10.0}


def test_accounts_of_other_weights_are_added_alike(database: DeckDatabase, scales: Scales) -> None:
    _done(database)

    scales.head = "second"

    # the read weighs 5: (10×5 + 10×5) ÷ (10×5 + 10×10)
    assert _made(database).estimate_head_pct == 0.6667


def test_an_account_that_cannot_be_weighed_leaves_the_read_and_is_tried_again(database: DeckDatabase, scales: Scales) -> None:
    _done(database)
    scales.costs["first"] = None
    made = _made(database)
    assert _values(made)[:2] == (1.0, 2.0)
    assert estimate_read_service.refresh(database) >= 0

    scales.costs["first"] = 10.0
    estimate_read_service.refresh(database)

    assert _values(_row(database, made.id))[:2] == (0.75, 1.25)
    assert estimate_read_service.refresh(database) == 0


def test_a_row_whose_hours_alone_were_corrected_takes_its_shares_once_the_same_day(database: DeckDatabase, clock: Clock) -> None:
    long_open = [_made(database) for _ in range(10)]
    clock.days += 10
    made = _made(database)
    _finish(database, long_open)
    with database.transaction() as connection:
        connection.execute("UPDATE items SET estimate_read = '{\"hours\": 1.0}', estimate_basis = NULL WHERE id = ?", (made.id,))
        item_rows.note_estimates_refreshed(connection, database.now()[:10])
    before = _row(database, made.id)

    assert estimate_read_service.refresh(database) > 0

    after = _row(database, made.id)
    assert after.estimate_hours == before.estimate_hours and after.updated_at == before.updated_at
    assert after.estimate_head_pct < before.estimate_head_pct and json.loads(after.estimate_read)["head"]["pct"] == before.estimate_head_pct
    lines = [event.payload for event in read_service.events_of(database, made.id) if event.kind is EventKind.ESTIMATE_CHANGED]
    assert set(lines[-1]) == {"estimate_head_pct", "estimate_children_pct", "auto"}
    assert estimate_read_service.refresh(database) == 0


def test_a_reason_keeps_all_three_and_a_later_write_reads_only_what_it_changes(database: DeckDatabase) -> None:
    _done(database)
    made = _made(database, estimate_why="a wide change")
    assert _values(made) == (1.0, 2.0, 1.0)

    same = item_service.update_item(database, tab("alpha"), made.id, dict(zip(
        ("estimate_head_pct", "estimate_children_pct", "estimate_hours"), _values(made)))).item
    changed = item_service.update_item(database, tab("alpha"), made.id, {"estimate_head_pct": 4.0}).item

    assert (_values(same), same.estimate_source) == ((1.0, 2.0, 1.0), "tab")
    assert changed.estimate_head_pct < 4.0 and _values(changed)[1:] == (2.0, 1.0)
    assert json.loads(changed.estimate_read)["head"]["pct"] == 4.0


def test_the_operator_s_shares_are_not_moved(database: DeckDatabase, clock: Clock) -> None:
    made = _made(database)
    item_service.update_item(database, HUMAN, made.id, {"estimate_head_pct": 7.0})
    _done(database)
    clock.days += 1

    estimate_read_service.refresh(database)

    held = _row(database, made.id)
    assert (held.estimate_head_pct, held.estimate_children_pct, held.estimate_source) == (7.0, 2.0, "operator")
