"""Deck looks for the words a row keeps as asked in the conversation the row came out of and marks the row: a row found there is one the operator asked for and does not go into the run by that,
what a tab must ask about does not change, another machine's conversation is asked about there (never for a book inside a boundary), and no row is looked at twice."""
from __future__ import annotations

import json
import urllib.error
from pathlib import Path

import pytest

import backend._common.config as config_mod
from backend.deck.doors import request_check
from backend.deck.rules.approval_line import requester_of, was_asked_by_operator
from backend.deck.service import item_service, read_service
from backend.peers import peer_call
from backend.tests.deck.builders import ESTIMATES, build_tree, estimated, tab, task
from backend.tests.deck.deck_env import CLIENT_TIER_ID, PUBLIC_CLIENT, deck_env, holding_project, make_tree  # noqa: F401
from backend.tests.deck.relay.two_machines import machines as two_machines_env  # noqa: F401

SAID = "物置の棚を週末までに片付けておいて"
ELSEWHERE = "/?ses=ses_elsewhere&at=2099-01-01T00:00:00+00:00"


@pytest.fixture
def conversation(tmp_path, monkeypatch) -> list[str]:
    """The record of the tab `ses_deck` holds `SAID`, typed long before any row of a test; no other tab has a record. → the tabs whose records were read."""
    path = tmp_path / "conversation.jsonl"
    row = {"type": "user", "origin": {"kind": "human"}, "timestamp": "2020-01-01T00:00:00Z", "message": {"role": "user", "content": SAID}}
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    read: list[str] = []

    def records(tab_id: str) -> list[Path]:
        read.append(tab_id)
        return [path] if tab_id == "ses_deck" else []

    monkeypatch.setattr(request_check, "head_records", records)
    return read


def add(env, project: int, title: str, *, book: str = "personal", words: str = SAID, **fields):
    answer = env.client.post("/deck/items", json={"tab": "ses_company" if book == "company" else "ses_deck", "book": book, "fields": {
        "level": "task", "no_depends": True, "parent_id": project, "title": title, "assignee": "me", "done_condition": "it works", "start_planned": "2099-12-01",
        "due": "2099-12-20", "request_text": words, "hold_reason": "The day was asked for", **ESTIMATES, **fields}})
    assert answer.status_code == 200, answer.text
    return answer.json()


def marks(env, item: int, book: str = "personal") -> list[str | None]:
    events = env.screen.get(f"/deck/operator/items/{book}/{item}/record").json()["events"]
    return [event["payload"]["request_words"] for event in events if "request_words" in event["payload"]]


def take_up(env, item: int) -> dict | None:
    answer = env.client.post(f"/deck/items/personal/{item}/start", json={"tab": "ses_deck", "session_id": "conv-ses_deck"})
    assert answer.status_code == 200, answer.text
    rows = {row["id"]: row for row in env.screen.get("/deck/operator/items", params={"book": "personal"}).json()["books"][0]["items"]}
    return rows[item]["started_by"]


def look(env) -> int:
    return env.screen.portal.call(request_check.look_in_books)


def test_a_row_whose_words_are_found_is_marked_stays_out_of_the_run_and_asks_nothing_new(deck_env, conversation):
    project = make_tree(deck_env)["project"]

    made = add(deck_env, project, "Found")
    item = made["item"]["id"]

    assert made["request_found"] is True and marks(deck_env, item) == [SAID]
    assert take_up(deck_env, item) is None
    path = f"/deck/items/personal/{item}"
    assert deck_env.client.patch(path, json={"tab": "ses_deck", "changes": {"title": "Renamed", "done_condition": "it is tidy"}}).status_code == 200
    assert deck_env.client.post(f"{path}/state", json={"tab": "ses_deck", "to": "cancelled", "reason": "not needed"}).status_code == 200


def test_a_row_whose_words_are_not_found_stays_out_and_one_on_the_operators_words_is_not_looked_at(deck_env, conversation):
    project = make_tree(deck_env)["project"]

    made = add(deck_env, project, "Not found", words="屋根の雨どいを来週のうちに掃除しておいて")
    said = deck_env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "operator_said": True, "fields": {
        "level": "task", "no_depends": True, "parent_id": project, "title": "On their words", "assignee": "me", "done_condition": "it works",
        "start_planned": "2099-12-01", "due": "2099-12-20", "request_text": SAID, "hold_reason": "The day was asked for", **ESTIMATES}}).json()

    assert made["request_found"] is False and marks(deck_env, made["item"]["id"]) == [None]
    assert take_up(deck_env, made["item"]["id"]) is None
    assert "request_found" not in said and marks(deck_env, said["item"]["id"]) == []


def test_a_look_that_fails_still_makes_the_row_and_the_patrol_marks_it_once(deck_env, conversation, monkeypatch):
    project = make_tree(deck_env)["project"]
    records = request_check.head_records

    def broken(tab_id: str):
        raise OSError("no disk")

    monkeypatch.setattr(request_check, "head_records", broken)
    made = add(deck_env, project, "Later")
    assert made["request_found"] is None and marks(deck_env, made["item"]["id"]) == []
    monkeypatch.setattr(request_check, "head_records", records)

    assert look(deck_env) == 1 and marks(deck_env, made["item"]["id"]) == [SAID]
    conversation.clear()
    assert look(deck_env) == 0 and conversation == []


def test_one_look_marks_no_more_than_its_share(deck_env, conversation, monkeypatch):
    project = make_tree(deck_env)["project"]
    monkeypatch.setattr(request_check, "head_records", lambda tab_id: (_ for _ in ()).throw(OSError("no disk")))
    for title in ("One", "Two", "Three"):
        add(deck_env, project, title)
    monkeypatch.setattr(request_check, "head_records", lambda tab_id: [])
    monkeypatch.setattr(request_check, "ROWS_PER_LOOK", 2)

    assert [look(deck_env), look(deck_env), look(deck_env)] == [2, 1, 0]


def test_a_row_with_a_link_that_cannot_be_read_does_not_keep_the_rows_after_it_from_being_looked_at(deck_env, conversation, monkeypatch):
    project = make_tree(deck_env)["project"]

    async def not_yet(declaration, database, item) -> None:
        return None

    monkeypatch.setattr(request_check, "look_at_made", not_yet)
    broken = add(deck_env, project, "Broken link", origin="//[x")["item"]["id"]
    after = add(deck_env, project, "After it")["item"]["id"]

    look(deck_env)

    assert marks(deck_env, after) == [SAID] and marks(deck_env, broken) == [None]


def test_a_row_given_to_another_tier_afterwards_is_still_asked_for_by_the_operator(database):
    project = build_tree(database)["project"]
    writer = tab("alpha", "ses_alpha")
    made = item_service.create_item(database, writer.with_operator_said("do it"), estimated(task(parent_id=project, hold_reason="Asked for that day"))).id
    item_service.update_item(database, writer, made, {"assignee": "beta"})

    events = read_service.events_of(database, made)

    assert not requester_of(events).human and was_asked_by_operator(events)


@pytest.mark.parametrize(("reply", "marked"), [
    ((200, {"ok": True, "known": True, "found": SAID}), [SAID]),
    ((200, {"ok": True, "known": True, "found": None}), [None]),
    (urllib.error.URLError("refused"), []),
    ((404, {"detail": "Not Found"}), []),
], ids=["said-there", "not-said-there", "no-answer", "a-version-without-the-door"])
def test_a_conversation_of_another_machine_is_asked_about_there(deck_env, conversation, monkeypatch, reply, marked):
    project = make_tree(deck_env)["project"]
    asked: list[dict] = []

    def call(url: str, payload: dict, timeout: float):
        asked.append(payload)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(peer_call, "_call_peer", call)
    monkeypatch.setattr(config_mod, "AGENT_MESSAGE_PEERS", {"home": {"url": "http://home.test"}})

    made = add(deck_env, project, "From elsewhere", origin=ELSEWHERE)

    assert marks(deck_env, made["item"]["id"]) == marked
    assert made["request_found"] is (None if not marked else marked[0] is not None)
    assert asked == [{"tab": "ses_elsewhere", "at": "2099-01-01T00:00:00+00:00", "text": SAID}]
    assert look(deck_env) == 0 and len(asked) == (1 if marked else 2)


def test_the_words_of_a_book_inside_a_boundary_never_leave_the_machine(deck_env, conversation, monkeypatch):
    project = holding_project(deck_env, "ses_company", "company")
    asked: list[str] = []
    monkeypatch.setattr(peer_call, "_call_peer", lambda url, payload, timeout: asked.append(url))
    monkeypatch.setattr(config_mod, "AGENT_MESSAGE_PEERS", {"home": {"url": "http://home.test"}})

    made = add(deck_env, project, "Kept inside", book="company", origin=ELSEWHERE)

    assert made["request_found"] is False and asked == [] and marks(deck_env, made["item"]["id"], "company") == [None]


def test_the_machine_that_keeps_the_book_asks_the_machine_of_the_tab(two_machines_env, conversation):
    env = two_machines_env
    project = make_tree(env)["project"]

    made = add(env, project, "Across")

    assert made["request_found"] is True and marks(env, made["item"]["id"]) == [SAID]
    assert env.machines.calls_to(request_check.REQUEST_WORDS_PATH)


def test_the_door_for_the_other_machine_answers_a_configured_machine_only(deck_env, conversation):
    body = {"tab": "ses_deck", "at": "2099-01-01T00:00:00+00:00", "text": SAID}

    assert deck_env.public.post(request_check.REQUEST_WORDS_PATH, json=body).status_code == 403
