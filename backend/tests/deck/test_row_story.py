"""A row is read without going to a conversation: a task a tab makes for the operator says what happened and how things stand, as a question does, and
every row says how it stands now in one line."""
from __future__ import annotations

import pytest

from backend.deck.doors.question_history import read_history
from backend.deck.doors.row_view import row_json
from backend.deck.doors.your_turn import read_your_turn
from backend.deck.refused import Refused
from backend.deck.rules.operator_do import DoSpec
from backend.deck.service import follow_service, item_service, question_service, read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import OPERATOR, State
from backend.tests.deck.builders import ESTIMATES, HUMAN, asked_form, build_tree, operator_task, tab, task

ALPHA = tab("alpha", "tab-alpha")
MISSING = ["missing_field:since_last", "missing_field:now_state"]
BARE = {"since_last": None, "now_state": None}
SINCE, NOW = "The new build is ready since yesterday.", "The key on the phone is still the old one."


def codes(write) -> list[str]:
    with pytest.raises(Refused) as refused:
        write()
    return list(refused.value.codes)


def shown(database: DeckDatabase, item_id: int) -> dict:
    return row_json("personal", read_service.get_item(database, item_id))


def test_a_tab_makes_a_task_for_the_operator_only_with_what_happened_and_how_it_stands(database: DeckDatabase) -> None:
    ids = build_tree(database)

    assert codes(lambda: item_service.create_item(database, ALPHA, operator_task(parent_id=ids["project"], **BARE))) == MISSING
    assert codes(lambda: item_service.create_item(database, ALPHA, operator_task(parent_id=ids["project"], since_last="See #325.", now_state=NOW))) == [
        "unreadable_words:since_last:#325"]
    made = item_service.create_item(database, ALPHA, operator_task(parent_id=ids["project"], since_last=SINCE, now_state=NOW)).id or 0

    assert (shown(database, made)["since_last"], shown(database, made)["now_state"]) == (SINCE, NOW)
    assert shown(database, made)["now_line"] == {"kind": "now_state", "text": NOW}
    assert read_history(database, made) == [], "what a task for the operator says is no question of theirs"
    item_service.create_item(database, HUMAN, operator_task(parent_id=ids["project"], **BARE))  # their own is asked nothing


def test_a_task_that_is_given_to_the_operator_later_is_asked_the_same_and_may_be_mended(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = item_service.create_item(database, ALPHA, task(parent_id=ids["project"], **ESTIMATES)).id or 0

    assert codes(lambda: item_service.update_item(database, ALPHA, row, {"assignee": OPERATOR})) == MISSING
    item_service.update_item(database, ALPHA, row, {"assignee": OPERATOR, "since_last": SINCE, "now_state": NOW})
    item_service.update_item(database, ALPHA, row, {"now_state": "The key is made and not on the phone."})

    assert shown(database, row)["now_state"] == "The key is made and not on the phone."
    assert codes(lambda: item_service.update_item(database, ALPHA, ids["task"], {"now_state": NOW})) == ["field_not_editable:now_state"]


def test_a_task_for_the_operator_that_says_neither_is_off_the_rules_of_the_tab_that_made_it(database: DeckDatabase) -> None:
    ids = build_tree(database)
    theirs = item_service.create_item(database, HUMAN, operator_task(parent_id=ids["project"], **BARE)).id or 0
    made = item_service.create_item(database, ALPHA, operator_task(parent_id=ids["project"], since_last=SINCE, now_state=NOW)).id or 0
    item_service.update_item(database, HUMAN, made, {"now_state": None, "since_last": None})

    off = {found.item.id: set(found.codes) for found in follow_service.rows_off_the_rules(database)}

    assert set(MISSING) <= off[made]
    assert not set(MISSING) & off.get(theirs, set())


def test_the_task_an_answer_makes_takes_the_words_given_else_those_of_the_question(database: DeckDatabase) -> None:
    ids = build_tree(database)
    words = asked_form(["Yes", "No"])
    said = ALPHA.with_operator_said("I will do it at home", quoted=True)

    for given, expected in (({}, (words["since_last"], words["now_state"])), ({"since_last": SINCE, "now_state": NOW}, (SINCE, NOW))):
        row = item_service.create_item(database, ALPHA, task(parent_id=ids["project"], **ESTIMATES)).id or 0
        question_service.ask_item(database, ALPHA, row, question="Make the key?", recommendation="Yes", candidates=["Yes", "No"], due="2026-12-09", **words)
        question_service.answer_question(database, said, row, "at home", operator_does=DoSpec("Make the key", "2026-12-25", "The key works", **given))
        do = [item for item in read_service.list_items(database) if item.title == "Make the key"][-1]
        assert (do.since_last, do.now_state) == expected


def test_a_question_asked_on_a_task_of_the_operator_is_a_question_of_its_own_in_the_history(database: DeckDatabase) -> None:
    ids = build_tree(database)
    theirs = item_service.create_item(database, ALPHA, operator_task(parent_id=ids["project"], since_last=SINCE, now_state=NOW)).id or 0
    question_service.ask_item(database, ALPHA, theirs, question="Which key?", recommendation="New", candidates=["New", "Old"], due="2026-12-09",
                              **asked_form(["New", "Old"]))

    assert [one.title for one in read_history(database, theirs)] == ["Which key?"]


@pytest.mark.parametrize("fields, line", [
    ({"state": State.DOING, "next_step": "Read the log"}, {"kind": "next_step", "text": "Read the log"}),
    ({"state": State.WAITING, "wait_condition": "The build to end", "next_step": "Read the log"}, {"kind": "wait_condition", "text": "The build to end"}),
    ({"state": State.WAITING, "waiting_on": OPERATOR, "wait_condition": "Which one?", "recommendation": "A", "next_step": "Ask"}, {"kind": "next_step", "text": "Ask"}),
    ({"state": State.DONE, "done_evidence": "The page loads in a second.\n\nclient #1", "next_step": "x"}, {"kind": "done_evidence", "text": "The page loads in a second."}),
    ({"state": State.CANCELLED, "cancel_reason": "Not needed any more"}, {"kind": "cancel_reason", "text": "Not needed any more"}),
    ({"state": State.TODO}, None),
])
def test_a_row_says_how_it_stands_now_in_one_line(fields: dict, line: dict | None) -> None:
    assert row_json("personal", task(id=1, **fields))["now_line"] == line


def test_your_turn_says_the_same_line_as_the_row(database: DeckDatabase) -> None:
    ids = build_tree(database)
    theirs = item_service.create_item(database, ALPHA, operator_task(parent_id=ids["project"], since_last=SINCE, now_state=NOW)).id or 0

    [entry] = read_your_turn([("personal", database)])["open"]

    assert entry["item"]["id"] == theirs and entry["item"]["now_line"] == shown(database, theirs)["now_line"]
