"""What the operator opens to see what a row is about: kept on the row as `<title>: <path or URL>`, written with a question or on a row that is there, left as it is by a
question written again without it, and refused when it is not in the form."""
from __future__ import annotations

import pytest

from backend.deck.doors.row_view import row_json
from backend.deck.refused import Refused
from backend.deck.rules.judged_text import judged_text
from backend.deck.rules.look_at import look_at_problems, split_entry
from backend.deck.service import item_service, question_service, read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.tests.deck.builders import asked_form, build_tree, tab

ALPHA = tab("alpha", "tab-alpha")
ASK = dict(question="Which colour?", recommendation="A", candidates=["A", "B"], due="2026-12-31", **asked_form(["A", "B"]))
PLAN = "The plan: ~/plans/week.md"


def test_a_question_keeps_what_to_open_and_one_written_again_without_it_leaves_it(database: DeckDatabase) -> None:
    task = build_tree(database)["task"]
    question_service.ask_item(database, ALPHA, task, **ASK, look_at=[PLAN])
    question_service.ask_item(database, ALPHA, task, **{**ASK, "question": "Which shade?"}, rewrite=True)
    row = read_service.get_item(database, task)
    assert (row.wait_condition, row.look_at) == ("Which shade?", (PLAN,))
    assert row_json("personal", row)["look_at"] == [PLAN]


def test_a_row_that_is_there_takes_it_and_the_answer_does_not_take_it_away(database: DeckDatabase) -> None:
    task = build_tree(database)["task"]
    question_service.ask_item(database, ALPHA, task, **ASK)
    item_service.update_item(database, ALPHA, task, {"look_at": [PLAN]})
    question_service.answer_question(database, ALPHA, task, "A")
    assert read_service.get_item(database, task).look_at == (PLAN,)
    item_service.update_item(database, ALPHA, task, {"look_at": []})
    assert read_service.get_item(database, task).look_at == ()


def test_an_entry_out_of_the_form_is_refused_and_nothing_is_written(database: DeckDatabase) -> None:
    task = build_tree(database)["task"]
    with pytest.raises(Refused) as asked:
        question_service.ask_item(database, ALPHA, task, **ASK, look_at=["~/plans/week.md"])
    with pytest.raises(Refused) as written:
        item_service.update_item(database, ALPHA, task, {"look_at": ["The plan: plans/week.md"]})
    assert (asked.value.codes, written.value.codes) == (["look_at_form:~/plans/week.md"], ["look_at_form:The plan: plans/week.md"])
    assert read_service.get_item(database, task).look_at == ()


def test_the_form_and_the_text_the_guard_judges() -> None:
    assert split_entry("計画書：https://example.com/a:1") == ("計画書", "https://example.com/a:1")
    assert split_entry("12:30 の表: /tmp/a b.md") == ("12:30 の表", "/tmp/a b.md")
    assert look_at_problems([PLAN, "x"]) == ["look_at_form:x"]
    assert PLAN in judged_text({"look_at": [PLAN]})
