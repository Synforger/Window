"""Where a row's conversation is when two machines are about: words go to the machine of the row's tab or tier and to no other tab when that machine
cannot be reached, "to the conversation" hands the screen the other machine's page, and a row names a tab of a configured machine."""
from __future__ import annotations

import sqlite3

import pytest

from backend.tests.deck.builders import asked_form
from backend.tests.deck.deck_env import DECK_TIER, deck_env, make_tree  # noqa: F401
from backend.tests.deck.relay.two_machines import URLS, machines  # noqa: F401
from backend.tests.deck.talk_env import records  # noqa: F401

CLIENT_TIER = "tiers/AP/tiers/Client"
ELSEWHERE_TIER = "tiers/Company"


@pytest.fixture
def two(records, machines):
    """The company has the tab `ses_client`, home has `ses_far`; the book `personal` is kept at home."""
    make_tree(machines)
    machines.machines.split(company={"ses_client": CLIENT_TIER}, home={"ses_far": DECK_TIER})
    return machines


def _on(env, machine: str, work):
    before = env.machines.now
    env.machines.use(machine)
    try:
        return work()
    finally:
        env.machines.use(before)


def _task(env, counterpart: str | None) -> int:
    rows = [item for book in env.screen.get("/deck/operator/items?book=personal").json()["books"] for item in book["items"]]
    task = next(item["id"] for item in rows if item["level"] == "task")
    if counterpart is not None:
        moved = env.screen.patch(f"/deck/operator/items/personal/{task}", json={"changes": {"counterpart_tab": counterpart}})
        assert moved.status_code == 200, moved.text
    return task


def _counterpart(env, row: int) -> str | None:
    books = _on(env, "home", lambda: env.screen.get("/deck/operator/items?book=personal").json()["books"])
    return next(item["counterpart_tab"] for book in books for item in book["items"] if item["id"] == row)


def _send(env, row: int, machine: str = "company"):
    sent = _on(env, machine, lambda: env.screen.post(f"/deck/operator/items/personal/{row}/message", json={"text": "go on"}))
    env.machines.flush()
    return sent


def _open(env, row: int, machine: str = "company"):
    return _on(env, machine, lambda: env.screen.post(f"/deck/operator/items/personal/{row}/conversation"))


def _typed_at(env) -> list[tuple[str, str]]:
    return [(where, tab) for where, tab, _ in env.machines.delivered]


def test_words_for_a_tier_that_has_its_tab_on_the_other_machine_go_there(two):
    row = _task(two, None)
    sent = _send(two, row)
    assert sent.status_code == 200, sent.text
    assert (sent.json()["tab"], _typed_at(two)) == ("home:ses_far", [("home", "ses_far")])


def test_words_for_a_tab_that_is_gone_on_the_other_machine_go_to_the_tab_of_its_tier_there(two):
    row = _task(two, "ses_closed")
    assert _send(two, row).json()["tab"] == "home:ses_far" and _typed_at(two) == [("home", "ses_far")]


def test_words_are_refused_when_the_machine_of_the_row_does_not_answer_and_no_tab_here_takes_them(two):
    there = _task(two, "ses_far")
    two.machines.down.add("home")
    for machine_down, row, screen in (("home", there, "company"),):
        refused = _send(two, row, screen)
        assert refused.status_code == 503 and refused.json()["detail"]["code"] == "deck_book_unreachable", refused.text
    two.machines.down.clear()
    two.machines.forget_health()
    ours = _task(two, "company:ses_client")
    two.machines.down.add("company")
    refused = _send(two, ours, "home")
    assert (refused.status_code, refused.json()["detail"]["code"]) == (503, "deck_tab_unreachable") and _typed_at(two) == []


def test_a_conversation_on_the_other_machine_is_answered_as_its_page_and_nothing_is_opened_or_taken_over(two):
    for screen, counterpart, machine, woken_there in (("company", "ses_far", "home", []), ("home", "company:ses_client", "company", [])):
        row = _task(two, counterpart)
        answer = _open(two, row, screen)
        assert answer.status_code == 200, answer.text
        assert answer.json()["machine"] == machine and answer.json()["url"].startswith(f"{URLS[machine]}/?deck=talk&book=personal&id={row}&title=")
        assert "tab" not in answer.json() and two.machines.woken == woken_there and _counterpart(two, row) == counterpart


def _needs_a_hand(env, row: int) -> None:
    """Make the row need a task of the operator's, so that a tab may put it on them with no question."""
    rows = [item for book in env.screen.get("/deck/operator/items?book=personal").json()["books"] for item in book["items"]]
    held = next(item for item in rows if item["id"] == row)
    made = env.screen.post("/deck/operator/items", json={"book": "personal", "fields": {
        "level": "task", "parent_id": held["parent_id"], "title": "By hand", "assignee": "operator", "due": held["due"], "done_condition": "done"}})
    assert made.status_code == 200, made.text
    tied = env.client.post("/deck/links", json={"tab": "ses_client", "book": "personal", "item_id": row, "kind": "depends", "other_id": made.json()["item"]["id"]})
    assert tied.status_code == 200, tied.text


def _put_on_the_operator(env, row: int, way: str, tab: str = "ses_client", **more) -> None:
    """The tab makes the row wait for the operator's hand, with no question asked: `wait` (the move) or `set` (the field)."""
    waits = {"waiting_on": "operator", "next_check": "2099-12-01"}
    sent = (env.client.post(f"/deck/items/personal/{row}/state", json={"tab": tab, "to": "waiting", **waits}) if way == "wait"
            else env.client.patch(f"/deck/items/personal/{row}", json={"tab": tab, "changes": {**waits, **more}}))
    assert sent.status_code == 200, sent.text


@pytest.mark.parametrize("way", ["wait", "set"])
def test_a_row_a_tab_put_on_the_operator_without_a_question_leads_back_to_that_tab_on_its_machine(two, way):
    row = _task(two, None)
    _needs_a_hand(two, row)
    _put_on_the_operator(two, row, way)
    assert _counterpart(two, row) == "company:ses_client"
    answer = _open(two, row, "home")
    assert answer.status_code == 200 and answer.json()["machine"] == "company", answer.text
    assert two.machines.woken == [] and _counterpart(two, row) == "company:ses_client"


def test_the_tab_a_write_names_and_the_tab_of_a_row_that_waits_already_are_left(two):
    row = _task(two, None)
    _needs_a_hand(two, row)
    _put_on_the_operator(two, row, "set", counterpart_tab="home:ses_far")
    named = _counterpart(two, row)
    _put_on_the_operator(two, row, "wait")
    assert named is not None and "ses_far" in named and _counterpart(two, row) == named


def test_the_operators_own_write_names_no_tab(two):
    row = _task(two, None)
    moved = two.screen.patch(f"/deck/operator/items/personal/{row}", json={"changes": {"waiting_on": "operator", "next_check": "2099-12-01"}})
    assert moved.status_code == 200 and _counterpart(two, row) is None, moved.text


def test_a_tab_written_with_this_machines_name_is_opened_here(two):
    row = _task(two, "company:ses_client")
    answer = _open(two, row)
    assert answer.status_code == 200 and (answer.json()["tab"], answer.json()["taken_over"]) == ("ses_client", False), answer.text


def test_a_conversation_whose_machine_does_not_answer_is_not_moved_to_a_tab_here(two):
    row = _task(two, "company:ses_client")
    two.machines.down.add("company")
    refused = _open(two, row, "home")
    assert (refused.status_code, refused.json()["detail"]["code"]) == (503, "deck_tab_unreachable"), refused.text
    assert two.machines.woken == [] and _counterpart(two, row) == "company:ses_client"


def test_a_tab_that_is_really_gone_on_the_other_machine_is_taken_over_as_before(two):
    row = _task(two, "company:ses_closed")
    asked = two.client.post(f"/deck/items/personal/{row}/ask", json={"tab": "ses_client", "question": "Which one?", "recommendation": "a",
                                                                     "candidates": ["a", "b"], "due": "2099-12-01", **asked_form(["a", "b"])})
    assert asked.status_code == 200, asked.text
    _task(two, "company:ses_closed")
    answer = _open(two, row, "home")
    assert answer.status_code == 200 and (answer.json()["tab"], answer.json()["taken_over"]) == ("ses_far", True), answer.text
    assert _counterpart(two, row) == "ses_far"


def test_a_row_takes_the_tab_of_a_configured_machine_and_of_no_other(two):
    row = _task(two, None)
    for tab, status in (("home:ses_far", 200), ("company:ses_any_1", 200), ("home:ses_closed", 400), ("nowhere:ses_far", 400), ("company:", 400)):
        changed = two.client.patch(f"/deck/items/personal/{row}", json={"tab": "ses_client", "changes": {"counterpart_tab": tab}})
        assert changed.status_code == status, (tab, changed.text)
        if status != 200:
            assert changed.json()["detail"]["params"]["codes"] == ["unknown_assignee:counterpart_tab"]
