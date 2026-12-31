"""`tabs deck`: the two words a task of the operator is made with (`--since-last`, `--now`) and the calls `add`, `set` and `answer` make of them."""
from __future__ import annotations

import pytest

from backend.cli.deck_plan import BadWords, plan_of


def test_the_two_words_of_a_task_of_the_operator_go_with_add_set_and_the_answer_that_makes_one() -> None:
    told = ("--since-last", "The build ran.", "--now", "It waits for your hand.")
    story = {"since_last": "The build ran.", "now_state": "It waits for your hand."}
    added = plan_of("add", ["task", "Make the key", "--assignee", "operator", *told], "ses_a", "conv-1")
    assert added.path == "/deck/items" and {name: added.body["fields"][name] for name in story} == story
    assert plan_of("set", ["5", *told], "ses_a", "conv-1").body["changes"] == story
    answered = plan_of("answer", ["5", "later", "--operator-does", "Make the key", "--due", "2026-12-25", "--done-condition", "The key works", *told], "ses_a", "conv-1")
    assert (answered.body["does_since_last"], answered.body["does_now"]) == (story["since_last"], story["now_state"])
    with pytest.raises(BadWords):
        plan_of("answer", ["5", "later", *told], "ses_a", "conv-1")
    with pytest.raises(BadWords):
        plan_of("add", ["task", "Read the notes", "--assignee", "me", *told], "ses_a", "conv-1")
