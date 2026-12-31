"""A wait whose rows are all closed is taken off by Deck: the row is not taken up again (`todo`), goes into the run when the operator asked for it or answered
what it waited on, and its holder is told once. A wait on something else is left alone."""
from __future__ import annotations

import pytest

from backend.tests.deck.deck_env import CLIENT_TIER_ID, DECK_TIER_ID, deck_env  # noqa: F401
from backend.tests.deck.run_look_env import (
    NEXT_CHECK, QUESTION, change, close, cut, later, move, pass_minutes, patrol, press, record_of, row_of, screen_row, settled, stop, tab_line, tab_row, told,
    wait, waited_while_running, world,  # noqa: F401
)

START = "実行中の行です。 始めてください"
BACK = "未着手へ戻しました"
READ_ANSWER = "進めない答えなら始めずに"


def released(env, item: int) -> bool:
    row = row_of(env, item)
    return (row["state"], row["waiting_on"], row["wait_condition"], row["next_check"]) == ("todo", None, None, None)


def two_lines(env, **wait_fields) -> tuple[int, int, int, int]:
    """A row that needs two rows and waits with `wait_fields`, `{first}` in them being the number of the first. → the row, the first, the second and the line
    to the second."""
    first, second = tab_row(env, "First"), tab_row(env, "Second")
    row = tab_row(env, "Waiting")
    link = tab_line(env, row, second)
    fields = {name: value.format(first=first) if value else value for name, value in wait_fields.items()}
    wait(env, row, depends=[first], **fields)
    return row, first, second, link


def test_a_wait_on_the_number_of_a_row_is_taken_off_in_the_write_that_closes_it(world):
    first = tab_row(world, "First")
    row = tab_row(world, "Waiting", CLIENT_TIER_ID)
    wait(world, row, waiting_on=f"personal#{first}", condition="the first is in", depends=[first])

    close(world, first)

    assert released(world, row) and row_of(world, row)["run"] is None
    (tab, text), = told(world, "unblocked", row)
    assert tab == "ses_client" and BACK in text and f"tabs deck record {row}" in text and "待ちに戻してください" in text and START not in text
    assert any(line["payload"].get("wait_released") == [first] for line in record_of(world, row))


@pytest.mark.parametrize("waiting_on", [DECK_TIER_ID, f"{DECK_TIER_ID}の確認", "tiers/AP/tiers/Deck"])
def test_a_wait_on_the_tier_that_holds_the_closed_row_is_taken_off(world, waiting_on):
    first = tab_row(world, "First")
    row = tab_row(world, "Waiting", CLIENT_TIER_ID)
    wait(world, row, waiting_on=waiting_on, depends=[first])

    close(world, first)

    assert released(world, row)


@pytest.mark.parametrize("waiting_on", ["the supplier's reply", CLIENT_TIER_ID, "ses_client"])
def test_a_wait_on_something_else_is_left_alone(world, waiting_on):
    first = tab_row(world, "First")
    row = tab_row(world, "Waiting")
    wait(world, row, waiting_on=waiting_on, depends=[first])

    close(world, first)
    patrol(world)

    assert (row_of(world, row)["state"], row_of(world, row)["waiting_on"]) == ("waiting", waiting_on)


def test_a_number_written_with_another_party_is_taken_off_and_the_notice_says_how_to_put_the_wait_back(world):
    first = tab_row(world, "First")
    row = tab_row(world, "Waiting")
    wait(world, row, waiting_on=f"#{first} and the reply of a supplier", depends=[first])

    close(world, first)

    assert released(world, row)
    (_, text), = told(world, "unblocked", row)
    assert "tabs deck record" in text and "待ちに戻してください" in text


@pytest.mark.parametrize(("condition", "taken_off"), [(None, True), ("#{first} is in", True), ("two weeks of watching", False)])
def test_a_wait_that_names_nobody_goes_by_what_its_condition_says(world, condition, taken_off):
    first = tab_row(world, "First")
    row = tab_row(world, "Waiting")
    wait(world, row, condition=condition.format(first=first) if condition else None, depends=[first])

    close(world, first)
    patrol(world)

    assert released(world, row) is taken_off and row_of(world, row)["state"] == ("todo" if taken_off else "waiting")


def test_the_patrol_takes_off_a_wait_that_ended_without_a_close_and_says_it_once(world):
    row, first, _, link = two_lines(world, waiting_on="#{first}")
    close(world, first)
    assert row_of(world, row)["state"] == "waiting"
    cut(world, link)

    later(world)

    assert released(world, row)
    before = len(told(world, "unblocked", row))
    assert any(BACK in text for _, text in told(world, "unblocked", row))
    later(world)
    assert len(told(world, "unblocked", row)) == before


def test_a_wait_written_after_the_row_it_names_closed_stays(world):
    row, first, _, link = two_lines(world, waiting_on="#{first}")
    close(world, first)
    change(world, row, wait_condition="watch it for a week")
    cut(world, link)

    later(world)

    assert (row_of(world, row)["state"], row_of(world, row)["wait_condition"]) == ("waiting", "watch it for a week")


def test_a_new_day_or_a_new_reason_does_not_make_an_old_wait_a_new_one(world):
    row, first, _, link = two_lines(world, waiting_on="#{first}")
    close(world, first)
    change(world, row, next_check="2099-12-09", hold_reason="Another day is needed")
    cut(world, link)

    later(world)

    assert released(world, row)


def test_a_line_to_another_book_keeps_the_wait(world):
    first = tab_row(world, "First")
    row = tab_row(world, "Waiting")
    pass_minutes(world)
    assert world.client.post("/deck/links", json={"tab": "ses_deck", "book": "personal", "item_id": row, "kind": "depends",
                                                  "external_db": "elsewhere"}).status_code == 200
    wait(world, row, waiting_on=f"#{first}", depends=[first])

    close(world, first)
    patrol(world)

    assert row_of(world, row)["state"] == "waiting"


def question_row(env) -> int:
    """A task whose tab has asked the operator about it."""
    item = tab_row(env, "Decide")
    assert env.client.post(f"/deck/items/personal/{item}/ask", json={"tab": "ses_deck", **QUESTION}).status_code == 200
    assert settled()
    return item


def answered_on_screen(env, item: int, text: str) -> None:
    pass_minutes(env)
    assert env.screen.post("/deck/operator/answer", json={"book": "personal", "item_id": item, "text": text}).status_code == 200
    assert settled()


def waiting_on_row(env, first: int, assignee: str = CLIENT_TIER_ID) -> int:
    row = tab_row(env, "Waiting", assignee)
    wait(env, row, waiting_on=f"#{first}", depends=[first])
    return row


def test_after_the_operators_answer_the_row_goes_into_the_run_and_is_told_to_read_it_first(world):
    asked = question_row(world)
    row = waiting_on_row(world, asked)
    answered_on_screen(world, asked, "do all of it")

    move(world, asked, "done", evidence="x https://example.test/proof")

    found = row_of(world, row)
    assert released(world, row) and found["run"] is not None
    assert (found["started_by"]["kind"], found["started_by"]["words"], found["started_by"]["item_id"], found["started_by"]["title"]) == (
        "answered", "do all of it", asked, "Decide")
    (tab, text), = told(world, "unblocked", row)
    assert tab == "ses_client" and START in text and READ_ANSWER in text and f"tabs deck show {asked}" in text
    patrol(world)
    assert len(told(world, "unblocked", row)) == 1 and told(world, "run_start", row) == []


def test_an_answer_a_tab_carries_counts_by_the_operators_words(world):
    asked = question_row(world)
    row = waiting_on_row(world, asked)
    pass_minutes(world)
    assert world.client.post(f"/deck/items/personal/{asked}/answer", json={"tab": "ses_deck", "answer": "A", "operator_said": True}).status_code == 200

    move(world, asked, "done", evidence="x https://example.test/proof")

    assert row_of(world, row)["started_by"]["words"] == "go ahead"


def test_an_answer_from_before_the_line_starts_nothing(world):
    asked = question_row(world)
    answered_on_screen(world, asked, "do all of it")
    row = waiting_on_row(world, asked)

    move(world, asked, "done", evidence="x https://example.test/proof")

    assert released(world, row) and row_of(world, row)["run"] is None


def test_a_row_the_operator_asked_for_goes_into_the_run_with_its_own_reason(world):
    first = tab_row(world, "First")
    row = screen_row(world, "Asked for", needs=(first,))
    wait(world, row, waiting_on=f"#{first}")

    close(world, first)

    assert released(world, row) and row_of(world, row)["started_by"]["kind"] == "given"
    (_, text), = told(world, "unblocked", row)
    assert START in text and BACK in text and READ_ANSWER not in text


def test_a_row_the_operator_stopped_does_not_go_back_into_the_run(world):
    first = tab_row(world, "First")
    row = screen_row(world, "Stopped", needs=(first,))
    press(world, row)
    stop(world, row)
    wait(world, row, waiting_on=f"#{first}")

    close(world, first)
    patrol(world)

    assert released(world, row) and row_of(world, row)["run"] is None
    assert all(START not in text for _, text in told(world, "unblocked", row))


def test_a_row_told_to_start_before_its_wait_is_taken_off_is_not_told_twice_and_is_still_looked_after(world):
    first, second = tab_row(world, "First"), tab_row(world, "Second")
    row = screen_row(world, "In the run")
    press(world, row)
    link = tab_line(world, row, second, hold_reason="The second comes first")
    tab_line(world, row, first, hold_reason="The first comes first too")
    waited_while_running(world, row, waiting_on=f"#{first}")
    close(world, first)
    cut(world, link)
    assert sum(START in text for _, text in told(world, "unblocked", row)) == 1
    change(world, row, hold_reason="It is still the first")

    patrol(world)

    assert released(world, row)
    assert sum(START in text for _, text in told(world, "unblocked", row)) == 1 and any(BACK in text for _, text in told(world, "unblocked", row))
    later(world)
    # one message names the rows of the tier, the drawn-in ones with it
    assert any(f"#{row}" in text for _, text in told(world, "run_nudge")) and len(told(world, "run_start", row)) == 1  # the one of the press
    later(world)
    assert row_of(world, row)["run"]["stuck"]
