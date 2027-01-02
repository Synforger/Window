"""What the operator settles reaches the tier of the tab that asked after that tab is closed, once, and the row then names the tab that took over; a
notice whose row moved on before it could be sent is given up unsent."""
from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from backend.deck.doors import notice_sender, open_books
from backend.deck.service import pending_notice_service
from backend.deck.store.book_declarations import read_declarations
from backend.tests.deck.builders import DO_STORY
from backend.tests.deck.deck_env import DECK_TIER, age_last_tries, ask_decision, deck_env, make_do, make_tree, wait_for  # noqa: F401
from backend.tests.deck.holder_env import agent_tree, put_tab_in_tier, record_placing

ASKER = "ses_asker"
QUESTION = {"title": "Which one?", "recommendation": "A", "candidates": ["A", "B"], "due": "2099-12-01"}
TEXTS = {"reason": "r", "summary": "puts a map forward", "context": "c", "since_last": "last", "now_state": "now", "if_passed": "then"}


def _database():
    declaration = next(book for book in read_declarations().books if book.name == "personal")
    return open_books.database_of(declaration)


def _owed() -> list:
    return pending_notice_service.owed_notices(_database())


def _settle(env) -> None:
    assert wait_for(lambda: not notice_sender._tasks)


def _told(env, kind: str) -> list[str]:
    """The tabs a notice of `kind` was typed into."""
    return [tab for tab, text in env.typed if f'kind="{kind}"' in text]


def _question_of_the_asker(env) -> int:
    """A task whose question the tab `ses_asker` of the Deck tier asked. → the task."""
    put_tab_in_tier(env, ASKER, DECK_TIER)
    asked = ask_decision(env, QUESTION, tab=ASKER)
    assert asked.status_code == 200, asked.text
    assert asked.json()["item"]["counterpart_tab"] == ASKER
    return asked.json()["item"]["id"]


def _answer(env, task: int) -> None:
    answered = env.screen.post("/deck/operator/answer", json={"book": "personal", "item_id": task, "recommend": True})
    assert answered.status_code == 200, answered.text
    _settle(env)


def _counterpart(env, task: int) -> str:
    books = env.screen.get("/deck/operator/items").json()["books"]
    return next(row["counterpart_tab"] for book in books if book["name"] == "personal" for row in book["items"] if row["id"] == task)


def test_an_answer_reaches_the_tab_of_the_tier_once_after_the_tab_that_asked_is_closed(deck_env):
    task = _question_of_the_asker(deck_env)
    del deck_env.tabs[ASKER]
    _answer(deck_env, task)
    assert _told(deck_env, "answered") == ["ses_deck"] and _owed() == []
    assert asyncio.run(notice_sender.resend_owed()) == 0 and _told(deck_env, "answered") == ["ses_deck"]
    assert _counterpart(deck_env, task) == "ses_deck"


def test_a_tier_with_no_tab_gets_one_placed_and_is_told_in_it(deck_env, monkeypatch):
    task = _question_of_the_asker(deck_env)
    agent_tree(deck_env, monkeypatch)
    placed = record_placing(deck_env, monkeypatch)
    del deck_env.tabs[ASKER], deck_env.tabs["ses_deck"]
    _answer(deck_env, task)
    assert [tier for _, tier in placed] == [DECK_TIER]
    assert _told(deck_env, "answered") == ["ses_placed"] and _owed() == []
    assert _counterpart(deck_env, task) == "ses_placed"


def test_an_open_tab_that_asked_is_told_itself_and_stays_the_one_the_row_names(deck_env):
    task = _question_of_the_asker(deck_env)
    _answer(deck_env, task)
    assert _told(deck_env, "answered") == [ASKER] and _counterpart(deck_env, task) == ASKER


def test_the_tab_of_the_tier_that_writes_the_answer_itself_is_not_told_of_it(deck_env):
    task = _question_of_the_asker(deck_env)
    del deck_env.tabs[ASKER]
    answered = deck_env.client.post(f"/deck/items/personal/{task}/answer", json={"tab": "ses_deck", "answer": "A", "operator_said": True})
    assert answered.status_code == 200, answered.text
    _settle(deck_env)
    assert _told(deck_env, "answered") == [] and _owed() == []


def test_a_did_it_reaches_the_tier_of_the_closed_tab_although_its_row_is_closed(deck_env):
    ids = make_tree(deck_env)
    put_tab_in_tier(deck_env, ASKER, DECK_TIER)
    made = deck_env.client.post("/deck/items", json={"tab": ASKER, "book": "personal", "fields": {
        "level": "task", "no_depends": True, "parent_id": ids["project"], "title": "Make the key", "assignee": "operator", "done_condition": "it works",
        "due": "2099-12-10", **DO_STORY}})
    assert made.status_code == 200, made.text
    del deck_env.tabs[ASKER]
    done = deck_env.screen.post(f"/deck/operator/items/personal/{made.json()['item']['id']}/state", json={"to": "done"})
    assert done.status_code == 200, done.text
    _settle(deck_env)
    assert _told(deck_env, "did") == ["ses_deck"] and _owed() == []


@pytest.mark.parametrize(("press", "kind"), [("decide", "decided"), ("withdraw", "withdrawn")])
def test_what_became_of_a_proposal_reaches_the_tier_of_the_closed_tab(deck_env, press, kind):
    ids = make_tree(deck_env)
    put_tab_in_tier(deck_env, ASKER, DECK_TIER)
    put = deck_env.client.post("/deck/proposals/personal/rows", json={"tab": ASKER, "proposal": "map", **TEXTS, "fields": {
        "level": "task", "no_depends": True, "parent_id": ids["project"], "title": "Map screen", "assignee": "me", "owner": "me", "due": "2099-12-10",
        "done_condition": "it works", "estimate_hours": 1, "estimate_head_pct": 0.1, "estimate_children_pct": 0.1}})
    assert put.status_code == 200, put.text
    del deck_env.tabs[ASKER]
    pressed = deck_env.screen.post(f"/deck/operator/proposals/personal/{put.json()['proposal']}/{press}", json={})
    assert pressed.status_code == 200, pressed.text
    _settle(deck_env)
    assert _told(deck_env, kind) == ["ses_deck"] and _owed() == []


def _given_to_the_client_and_not_delivered(env) -> int:
    """A task given to the Client tier whose notice is still owed: the tab could not take it. → the task."""
    ids = make_tree(env)
    env.fail["ses_client"] = HTTPException(409, detail={"code": "agent_message_receiver_not_ready", "message": "nothing typed"})
    made = env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "fields": {
        "level": "task", "no_depends": True, "parent_id": ids["project"], "title": "Sign it", "assignee": "agent_a:tiers/AP/tiers/Client",
        "done_condition": "signed", "start_planned": "2099-12-01", "due": "2099-12-10", "estimate_hours": 1, "estimate_head_pct": 0.1,
        "estimate_children_pct": 0.1}})
    assert made.status_code == 200, made.text
    _settle(env)
    del env.fail["ses_client"]
    assert [pending.notice.kind.value for pending in _owed()] == ["assigned"]
    return made.json()["item"]["id"]


@pytest.mark.parametrize("moved", [{"to": "cancelled", "reason": "not needed"}, None])
def test_a_given_row_that_was_closed_or_given_on_before_the_send_is_not_told(deck_env, caplog, moved):
    task = _given_to_the_client_and_not_delivered(deck_env)
    if moved:
        changed = deck_env.screen.post(f"/deck/operator/items/personal/{task}/state", json=moved)
    else:
        changed = deck_env.screen.patch(f"/deck/operator/items/personal/{task}", json={"changes": {"assignee": "agent_a:tiers/AP/tiers/Deck"}})
    assert changed.status_code == 200, changed.text
    _settle(deck_env)
    with caplog.at_level("INFO", logger="backend.deck.doors.notice_sender"):
        asyncio.run(notice_sender.resend_owed())
    assert [text for tab, text in deck_env.typed if tab == "ses_client"] == []
    assert not [pending for pending in _owed() if pending.notice.to.endswith("Client")]
    assert ("row_closed" if moved else "given_to_another") in caplog.text


def test_a_given_row_that_still_stands_is_told_on_the_next_pass(deck_env):
    _given_to_the_client_and_not_delivered(deck_env)
    age_last_tries()
    assert asyncio.run(notice_sender.resend_owed()) == 1
    assert _told(deck_env, "assigned") == ["ses_client"]
