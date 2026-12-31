"""A question the operator answered is not asked again: a row asks only while it waits on them and its last question has no answer. A tab's write that puts a row on
the operator with no question and no do of theirs is refused, and a row that stands so is a wait with no button, listed to its holder as off the rules."""
from __future__ import annotations

import pytest

from backend.deck.doors.book_reader import read_rows
from backend.deck.doors.question_history import read_history
from backend.deck.doors.row_view import row_json
from backend.deck.doors.your_turn import read_your_turn
from backend.deck.refused import Refused
from backend.deck.rules.push_lines import turn_lines
from backend.deck.service import follow_service, item_service, link_service, question_service, read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import OPERATOR, LinkKind, State
from backend.tests.deck.builders import ESTIMATES, HUMAN, asked_form, build_tree, operator_task, tab, task

ALPHA = tab("alpha", "ses_alpha")
SAID = ALPHA.with_operator_said("wait for me on this one")
ELSEWHERE = ["question_not_on_this_row"]


def codes(write) -> list[str]:
    with pytest.raises(Refused) as refused:
        write()
    return list(refused.value.codes)


def made(database: DeckDatabase, ids: dict[str, int], **fields) -> int:
    return item_service.create_item(database, HUMAN, task(parent_id=ids["project"], assignee="alpha", **{**ESTIMATES, **fields})).id or 0


def ask(database: DeckDatabase, item_id: int, question: str = "Which one?") -> None:
    question_service.ask_item(database, ALPHA, item_id, question=question, recommendation="A", candidates=["A", "B"], due="2026-12-09",
                              **asked_form(["A", "B"]))


def answered(database: DeckDatabase, ids: dict[str, int]) -> int:
    """A row whose one question the operator answered."""
    item_id = made(database, ids)
    ask(database, item_id)
    question_service.answer_question(database, HUMAN, item_id, "B")
    return item_id


def put_on_operator(database: DeckDatabase, writer, item_id: int):
    return item_service.update_item(database, writer, item_id, {"waiting_on": OPERATOR, "next_check": "2099-01-01"})


def stray(database: DeckDatabase, ids: dict[str, int]) -> int:
    """A row that stands on the operator with no open question, written before the rule (the operator's own write makes that shape now)."""
    item_id = answered(database, ids)
    put_on_operator(database, HUMAN, item_id)
    return item_id


def turn(database: DeckDatabase) -> dict:
    return read_your_turn([("personal", database)])


def test_a_tab_may_not_put_a_row_on_the_operator_with_no_question_and_no_do(database: DeckDatabase) -> None:
    ids = build_tree(database)
    after_answer, never_asked = answered(database, ids), made(database, ids)
    at_work = item_service.create_item(database, ALPHA, task(parent_id=ids["project"], **ESTIMATES)).id or 0  # nobody asked for it, so no run holds it
    item_service.start_item(database, ALPHA, at_work, "session-one")

    for item_id in (after_answer, never_asked, at_work):
        assert codes(lambda: put_on_operator(database, ALPHA, item_id)) == ELSEWHERE
        assert read_service.get_item(database, item_id).waiting_on is None
    assert codes(lambda: item_service.create_item(database, ALPHA, task(parent_id=ids["project"], state=State.WAITING, waiting_on=OPERATOR,
                                                                         next_check="2099-01-01", **ESTIMATES))) == ELSEWHERE

    put_on_operator(database, SAID, never_asked)
    put_on_operator(database, HUMAN, after_answer)


def test_a_row_that_needs_a_do_of_the_operator_may_wait_on_them(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = made(database, ids)
    theirs = item_service.create_item(database, HUMAN, operator_task(parent_id=ids["project"])).id or 0
    link_service.add_link(database, ALPHA, row, LinkKind.DEPENDS, theirs)

    put_on_operator(database, ALPHA, row)


def test_an_answered_question_is_not_on_the_turn_again(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = stray(database, ids)

    picture = turn(database)
    [entry] = [one for one in picture["open"] if one["item"]["id"] == row]
    assert entry["kind"] == "wait"
    shown = entry["item"]
    assert shown["recommendation"] is None and shown["conclusion"] is None and shown["candidates"] == [] and shown["outcomes"] == []
    assert picture["count"] == 0
    assert [line.key for line in turn_lines("personal", picture)] == []
    [read] = [one for one in read_rows(database, "personal") if one["id"] == row]
    assert read["turn_kind"] == "wait" and read["recommendation"] is None
    [history] = read_history(database, row)
    assert (history.recommendation, history.candidates, history.answer) == ("A", ("A", "B"), "B")


def test_an_answered_row_takes_no_second_answer_and_may_be_asked_anew(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = stray(database, ids)

    assert codes(lambda: question_service.answer_question(database, HUMAN, row, "A")) == ["not_asking"]
    ask(database, row, "And the colour?")

    assert [(one.title, one.answer) for one in read_history(database, row)] == [("And the colour?", None), ("Which one?", "B")]
    [entry] = turn(database)["open"]
    assert entry["kind"] == "question" and entry["item"]["recommendation"] == "A"


def test_a_row_on_the_operator_with_no_question_is_off_the_rules(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row, asking = stray(database, ids), made(database, ids)
    ask(database, asking)

    off = {found.item.id: found.codes for found in follow_service.rows_off_the_rules(database)}

    assert ELSEWHERE[0] in off[row]
    assert ELSEWHERE[0] not in off.get(asking, ())


def test_a_do_of_the_operator_stays_a_do_when_a_stray_wait_is_written_on_it(database: DeckDatabase) -> None:
    ids = build_tree(database)
    theirs = item_service.create_item(database, HUMAN, operator_task(parent_id=ids["project"])).id or 0
    put_on_operator(database, HUMAN, theirs)

    assert [(one["item"]["id"], one["kind"]) for one in turn(database)["open"]] == [(theirs, "do")]


def test_the_row_json_of_a_question_that_waits_shows_its_fields(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = made(database, ids)
    ask(database, row)

    shown = row_json("personal", read_service.get_item(database, row))

    assert shown["recommendation"] == "A" and shown["candidates"] == ["A", "B"] and shown["outcomes"]
