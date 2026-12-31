"""A project is not done (nor cancelled) while an open row stands below it: `open_row_below:<number>` for each, the same judgement for both closes, a provisional row kept as it stood
included. Nothing is written when it is refused, and the row goes through once the rows below are closed."""
from __future__ import annotations

import pytest

from backend.deck.refused import Refused
from backend.deck.service import item_service, read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import State
from backend.tests.deck.builders import HUMAN, build_tree, estimated, operator_task, project, step, tab

ALPHA = tab("alpha", "tab-alpha")
PROOF = "done https://example.test/proof"


def codes(call) -> list[str]:
    with pytest.raises(Refused) as caught:
        call()
    return list(caught.value.codes)


def close(database: DeckDatabase, row: int, **more):
    return item_service.move_state(database, ALPHA, row, State.DONE, evidence=PROOF, **more)


def test_a_project_is_not_done_while_a_task_below_it_is_open_and_nothing_is_written(database: DeckDatabase) -> None:
    ids = build_tree(database)
    assert codes(lambda: close(database, ids["project"])) == [f"open_row_below:{ids['task']}"]
    assert read_service.get_item(database, ids["project"]).state is not State.DONE


def test_every_open_row_below_is_named_and_a_closed_one_is_not(database: DeckDatabase) -> None:
    ids = build_tree(database)
    second = item_service.create_item(database, ALPHA, operator_task(parent_id=ids["project"], title="second")).id
    closed = item_service.create_item(database, ALPHA, estimated(step(parent_id=ids["project"], title="closed"))).id
    item_service.move_state(database, HUMAN, closed, State.CANCELLED, reason="not needed")
    assert codes(lambda: close(database, ids["project"])) == [f"open_row_below:{ids['task']}", f"open_row_below:{second}"]


def test_cancelling_is_judged_the_same_way(database: DeckDatabase) -> None:
    ids = build_tree(database)
    assert codes(lambda: item_service.move_state(database, HUMAN, ids["project"], State.CANCELLED, reason="drop")) == [f"open_row_below:{ids['task']}"]


def test_a_project_is_done_once_the_rows_below_are_closed(database: DeckDatabase) -> None:
    ids = build_tree(database)
    item_service.move_state(database, HUMAN, ids["task"], State.CANCELLED, reason="not needed")
    assert close(database, ids["project"]).item.state is State.DONE


def test_a_provisional_project_kept_as_it_stood_is_not_closed_over_an_open_row_either(database: DeckDatabase) -> None:
    ids = build_tree(database)
    held = item_service.create_item(database, ALPHA, project(parent_id=ids["goal"], title="kept", state=State.PROVISIONAL)).id
    below = item_service.create_item(database, ALPHA, estimated(step(parent_id=held, state=State.PROVISIONAL))).id
    assert codes(lambda: close(database, held)) == [f"open_row_below:{below}"]
    assert read_service.get_item(database, held).state is State.PROVISIONAL


def test_a_task_the_operator_holds_is_closed_with_no_row_below_to_ask_about(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = item_service.create_item(database, ALPHA, operator_task(parent_id=ids["project"])).id
    assert item_service.move_state(database, HUMAN, row, State.DONE).item.state is State.DONE
