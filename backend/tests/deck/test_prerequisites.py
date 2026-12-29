"""What a row needs done first (`rules/prerequisites.py`): a row waits until every row it depends on is closed, done or cancelled, and the order,
the notices and the refusal to take it up all judge that the same way."""
from __future__ import annotations

import pytest

from backend.deck.refused import Refused
from backend.deck.rules.priority_order import order_heads
from backend.deck.service import item_service, link_service, read_service
from backend.deck.vocabulary import EventKind, LinkKind, NoticeKind, State
from backend.tests.deck.builders import ACTUALS, ESTIMATES, HUMAN, build_tree, tab, task

ALPHA = tab("alpha", "tab-alpha")
CLOSINGS = [(State.DONE, {"evidence": "see /tmp/out.txt"}), (State.CANCELLED, {"reason": "not needed"})]


def _waiting_pair(database) -> tuple[int, int]:
    """Two tasks of a project, the second depending on the first. → (the first, the one that waits)."""
    ids = build_tree(database)
    first = item_service.create_item(database, HUMAN, task(parent_id=ids["project"], title="first", **ACTUALS)).id or 0
    waiting = item_service.create_item(database, HUMAN, task(parent_id=ids["project"], title="waiting", **ESTIMATES)).id or 0
    link_service.add_link(database, ALPHA, waiting, LinkKind.DEPENDS, first)
    return first, waiting


def _parent_of(database, item_id: int) -> int:
    return read_service.get_item(database, item_id).parent_id or 0


@pytest.mark.parametrize("state, carried", CLOSINGS)
def test_closing_the_row_waited_for_tells_the_holder_of_the_waiting_row(database, state: State, carried: dict) -> None:
    first, waiting = _waiting_pair(database)
    result = item_service.move_state(database, HUMAN, first, state, **carried)
    assert [(notice.kind, notice.to, notice.item_id) for notice in result.notices] == [(NoticeKind.UNBLOCKED, "alpha", waiting)]
    assert [event.payload["prerequisite_id"] for event in read_service.events_of(database, waiting)
            if event.kind is EventKind.DEPENDENCY_RESOLVED] == [first]


@pytest.mark.parametrize("state, carried", CLOSINGS)
def test_a_row_whose_prerequisite_is_closed_is_no_longer_held_back_in_the_order_and_is_taken_up(database, state: State, carried: dict) -> None:
    first, waiting = _waiting_pair(database)
    with pytest.raises(Refused) as refused:
        item_service.move_state(database, ALPHA, waiting, State.DOING)
    assert list(refused.value.codes) == [f"dependency_open:{first}"]
    item_service.move_state(database, HUMAN, first, state, **carried)
    heads = order_heads(read_service.list_items(database), read_service.list_links(database), database.today())
    assert heads[waiting][0] == 0  # not blocked
    assert item_service.move_state(database, ALPHA, waiting, State.DOING).item.state is State.DOING


def test_cutting_the_last_open_line_tells_the_holder_when_the_other_row_waited_for_was_cancelled(database) -> None:
    first, waiting = _waiting_pair(database)
    second = item_service.create_item(database, HUMAN, task(parent_id=_parent_of(database, first), title="second")).id or 0
    line = link_service.add_link(database, ALPHA, waiting, LinkKind.DEPENDS, second)
    assert item_service.move_state(database, HUMAN, first, State.CANCELLED, reason="not needed").notices == ()
    notices = link_service.remove_link(database, ALPHA, line.id or 0)
    assert [(notice.kind, notice.item_id) for notice in notices] == [(NoticeKind.UNBLOCKED, waiting)]
