"""A book kept on the other machine (`personal peer:home`), written and read by a tab of this machine: the call is carried to the machine that keeps it, which runs its own door with the
tab as the writer (`<machine>:<tab>`), and the answer comes back as it was given. Two machines are played by one process (`two_machines.py`)."""
from __future__ import annotations

import logging

import pytest

from backend.deck.relay import relay_route, relay_take
from backend.deck.relay.relayed_caller import words_of
from backend.tests.deck.builders import asked_form
from backend.tests.deck.deck_env import deck_env, files_holding, make_do, make_tree, record_commands  # noqa: F401
from backend.tests.deck.relay.two_machines import machines  # noqa: F401

ASK = {"question": "Which one?", "recommendation": "A", "candidates": ["A", "B"], "due": "2099-12-01", **asked_form(["A", "B"])}


def _error(response) -> tuple[int, str]:
    return response.status_code, response.json()["detail"]["code"]


def _at_home(env, work):
    """Run `work()` as the home machine, and come back."""
    env.machines.use("home")
    try:
        return work()
    finally:
        env.machines.use("company")


def _rows_at_home(env) -> list[dict]:
    return _at_home(env, lambda: env.client.get("/deck/items", params={"tab": "ses_deck", "book": "personal", "state": "all"}).json()["items"])


def _record_at_home(env, item: int) -> list[dict]:
    return _at_home(env, lambda: env.client.get(f"/deck/items/personal/{item}/record", params={"tab": "ses_deck"}).json()["events"])


def test_a_tab_adds_sets_finishes_asks_and_answers_a_row_of_the_book_the_other_machine_keeps(machines):
    ids = make_tree(machines)
    assert not (machines.root / "state" / "personal.sqlite").exists() and (machines.root / "home" / "personal.sqlite").exists()
    assert {row["title"] for row in _rows_at_home(machines)} == {"Goal", "Project", "Task"}
    assert machines.client.get(f"/deck/items/personal/{ids['task']}", params={"tab": "ses_deck"}).json()["item"]["title"] == "Task"

    changed = machines.client.patch(f"/deck/items/personal/{ids['task']}", json={"tab": "ses_deck", "changes": {"title": "Task, renamed"}})
    assert changed.status_code == 200 and changed.json()["item"]["title"] == "Task, renamed"
    asked = machines.client.post(f"/deck/items/personal/{ids['task']}/ask", json={"tab": "ses_deck", **ASK})
    assert asked.status_code == 200 and asked.json()["item"]["state"] == "waiting"
    answered = machines.client.post(f"/deck/items/personal/{ids['task']}/answer", json={"tab": "ses_deck", "answer": "A", "operator_quote": "put it in"})
    assert answered.status_code == 200, answered.text
    done = machines.client.post(f"/deck/items/personal/{ids['task']}/state", json={"tab": "ses_deck", "to": "done", "evidence": "a commit https://example.test/proof"})
    assert done.status_code == 200 and done.json()["item"]["state"] == "done"

    # written at home as the tab of the other machine, and the operator's words kept with the answer
    record = _record_at_home(machines, ids["task"])
    writers = {(event["writer_kind"], event["writer_id"]) for event in record}
    assert ("tab", "company:ses_deck") in writers and not any(writer_id == "ses_deck" for _, writer_id in writers)
    assert any("put it in" in str(event["payload"]) for event in record)
    goal = _record_at_home(machines, ids["goal"])
    assert {(event["writer_kind"], event["writer_id"]) for event in goal} == {("human", "operator@company")}


def test_a_refusal_of_the_door_at_home_comes_back_as_it_was_given(machines):
    ids = make_tree(machines)
    refused = machines.client.post(f"/deck/items/personal/{ids['goal']}/ask", json={"tab": "ses_deck", **ASK})
    assert _error(refused) == (409, "deck_refused") and refused.json()["detail"]["params"]["codes"] == ["ask_under_not_task"]
    missing = machines.client.get("/deck/items/personal/999", params={"tab": "ses_deck"})
    at_home = _at_home(machines, lambda: machines.client.get("/deck/items/personal/999", params={"tab": "ses_deck"}))
    assert (missing.status_code, missing.json()) == (at_home.status_code, at_home.json())


def test_the_operators_words_are_read_here_and_a_quote_that_is_not_in_the_record_is_not_carried(machines):
    ids = make_tree(machines)
    machines.machines.calls.clear()
    refused = machines.client.post(f"/deck/items/personal/{ids['task']}/state", json={"tab": "ses_deck", "to": "cancelled", "reason": "no", "operator_quote": "never said this"})
    assert _error(refused) == (409, "deck_refused") and refused.json()["detail"]["params"]["codes"] == ["operator_quote_not_found"]
    assert machines.machines.calls_to("/agent-messages/deck/relay") == []


def test_the_guard_judges_the_words_of_a_write_for_the_place_of_the_book_before_it_goes(machines):
    ids = make_tree(machines)
    machines.machines.calls.clear()
    machines.guard.answer(write={"refuse_containing": "SECRET", "reason": "outside the boundary"})
    refused = machines.client.post(f"/deck/items/personal/{ids['task']}/log", json={"tab": "ses_deck", "what": "the SECRET is here"})
    assert _error(refused) == (403, "deck_refused")
    assert machines.machines.calls_to("/agent-messages/deck/relay") == []
    asked = [call for call in machines.guard.calls("write") if call["flags"]["--to-place"] == str(machines.root / "state")]
    assert asked and "SECRET" in asked[-1]["text"]


TYPED = "only-in-the-record"
LATER, EARLIER = "2099-01-01T00:00:00.000Z", "2000-01-01T00:00:00.000Z"


def _ran_at_the_other_machine(env, item: int):
    return env.client.post(f"/deck/items/personal/{item}/state",
                           json={"tab": "ses_deck", "to": "done", "operator_ran": True, "evidence": "The new key answers the health check"})


def _refused_and_still_open(env, response, item: int, status: int) -> None:
    assert response.status_code == status, response.text
    assert [row["state"] for row in _rows_at_home(env) if row["id"] == item] == ["todo"]


def test_a_tab_closes_a_do_of_the_other_machine_on_a_command_the_operator_ran_here_and_only_the_time_is_carried(machines, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    ids = make_tree(machines)
    row = make_do(machines, ids["project"])
    carried: list = []
    send = machines.machines.call
    monkeypatch.setattr("backend.peers.peer_call._call_peer", lambda url, payload, timeout: carried.append(payload) or send(url, payload, timeout))

    path = record_commands(machines, monkeypatch, (EARLIER, f"login {TYPED}"))
    early = _ran_at_the_other_machine(machines, row)
    _refused_and_still_open(machines, early, row, 409)
    assert early.json()["detail"]["params"]["codes"] == ["no_operator_command"]

    record_commands(machines, monkeypatch, (LATER, f"login {TYPED}"))
    closed = _ran_at_the_other_machine(machines, row)
    assert closed.status_code == 200 and closed.json()["item"]["state"] == "done", closed.text
    (moved,) = [event for event in _record_at_home(machines, row) if event["payload"].get("to") == "done"]
    assert moved["writer_id"] == "company:ses_deck" and moved["payload"]["operator_ran_at"] == "2099-01-01T00:00:00+00:00"
    assert [body["operator_words"] for body in carried if body and body.get("operator_words")][-1] == {"kind": "ran", "text": LATER}
    assert TYPED not in str(carried) + early.text + closed.text + caplog.text and files_holding(machines.root, TYPED, but=path) == []
    assert all(LATER not in call["text"] for call in machines.guard.calls("write"))


def test_a_machine_of_an_older_version_refuses_a_close_on_a_command_and_does_not_close_the_row(machines, monkeypatch):
    ids = make_tree(machines)
    row = make_do(machines, ids["project"])
    record_commands(machines, monkeypatch, (LATER, "true"))
    with monkeypatch.context() as older_keeper:
        older_keeper.setattr(relay_take, "words_of", lambda raw: None if isinstance(raw, dict) and raw.get("kind") == "ran" else words_of(raw))
        _refused_and_still_open(machines, _ran_at_the_other_machine(machines, row), row, 400)
    with monkeypatch.context() as older_sender:
        checked = relay_route.checked_words
        older_sender.setattr(relay_route, "checked_words", lambda tab, said, quote, **newer: checked(tab, said, quote))
        refused = _ran_at_the_other_machine(machines, row)
        _refused_and_still_open(machines, refused, row, 409)
        assert refused.json()["detail"]["params"]["codes"] == ["no_operator_command"]


@pytest.mark.parametrize("text", [f"login {TYPED}", "<bash-input>ls</bash-input>", ""])
def test_a_carried_time_of_a_command_is_a_time_and_nothing_else(text):
    assert words_of({"kind": "ran", "text": text}) is None
    assert words_of({"kind": "ran", "text": LATER}).text == LATER


def test_a_tab_named_as_the_holder_of_a_row_by_its_machine_and_id_holds_it_and_no_other_tab_does(machines):
    """A tier that is not to be written in the book is named by its tab (`company:ses_deck`)."""
    ids = make_tree(machines)
    given = _at_home(machines, lambda: machines.client.patch(f"/deck/items/personal/{ids['task']}", json={"tab": "ses_deck", "changes": {"assignee": "company:ses_deck"}}))
    assert given.status_code == 200 and given.json()["item"]["assignee"] == "company:ses_deck"
    row = f"/deck/items/personal/{ids['task']}"
    done = {"tab": "ses_deck", "to": "done", "evidence": "a commit https://example.test/proof"}

    refused = _at_home(machines, lambda: machines.client.post(f"{row}/state", json=done))
    assert refused.json()["detail"]["params"]["codes"] == ["not_the_closer:task"]
    mine = machines.client.get("/deck/mine", params={"tab": "ses_deck", "book": "personal"}).json()["items"]
    assert ids["task"] in [found["id"] for found in mine]
    logged = machines.client.post(f"{row}/log", json={"tab": "ses_deck", "what": "half of it", "next": "the other half"})
    assert logged.status_code == 200 and "guest" not in logged.json(), logged.text
    closed = machines.client.post(f"{row}/state", json=done)
    assert closed.status_code == 200 and closed.json()["item"]["state"] == "done", closed.text


def test_a_tab_of_the_machine_that_keeps_the_book_is_read_as_its_tier_and_one_that_is_not_there_is_refused(machines):
    ids = make_tree(machines)

    def give(name: str):
        return _at_home(machines, lambda: machines.client.patch(f"/deck/items/personal/{ids['task']}", json={"tab": "ses_deck", "changes": {"assignee": name}}))

    tier = give("me").json()["item"]["assignee"]
    assert give("home:ses_deck").json()["item"]["assignee"] == tier != "home:ses_deck"
    assert give("home:ses_gone").json()["detail"]["params"]["codes"] == ["unknown_assignee:assignee"]
