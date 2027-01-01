"""A book kept on a machine that is there and does not give the answer: one that is slow, and one that answers with an error and no reason. Neither is told as a stopped backend,
a read and a write say what each of them is, and a slow machine is asked again by the next call."""
from __future__ import annotations

import pytest

from backend.deck.doors import peer_books
from backend.deck.relay import relay_send
from backend.peers import peer_health_store
from backend.tests.deck.deck_env import deck_env, make_tree  # noqa: F401
from backend.tests.deck.relay.two_machines import machines  # noqa: F401

TAB = {"tab": "ses_deck"}
SHORT_SEC = 0.3
MAYBE_WRITTEN = "書けたかもしれません"
NOT_WRITTEN = "書いていません"


@pytest.fixture
def short_waits(monkeypatch):
    for module, name in ((relay_send, "PEER_LIST_TIMEOUT_SEC"), (relay_send, "RELAY_TIMEOUT_SEC"), (peer_books, "PEER_LIST_TIMEOUT_SEC")):
        monkeypatch.setattr(module, name, SHORT_SEC, raising=False)


def _tree(env) -> dict[str, int]:
    ids = make_tree(env)
    env.guard.answer(covers={})
    return ids


def _show(env, ids):
    return env.client.get(f"/deck/items/personal/{ids['task']}", params=TAB)


def _add(env):
    return env.client.post("/deck/items", json={**TAB, "operator_said": True, "fields": {"level": "goal", "title": "x", "owner": "me", "done_condition": "x"}})


def _detail(response, status: int = 503) -> dict:
    assert response.status_code == status, response.text
    return response.json()["detail"]


def test_a_slow_machine_is_not_written_down_as_stopped_and_the_next_call_asks_it(machines, short_waits):
    ids = _tree(machines)
    machines.machines.slow.add("home")
    told = _detail(_show(machines, ids))
    assert (told["code"], told["params"]["why"], told["params"]["sent"]) == ("deck_book_unreachable", "slow", True)
    assert NOT_WRITTEN not in told["message"] and MAYBE_WRITTEN not in told["message"]
    assert (peer_health_store.get("home") or {}).get("ok") is not False
    left_out = machines.client.get("/deck/mine", params=TAB).json()["unreachable_books"]
    assert [(one["book"], one["why"]) for one in left_out] == [("personal", "slow")]
    machines.machines.slow.clear()
    assert _show(machines, ids).status_code == 200


def test_a_write_to_a_slow_machine_says_it_may_have_been_written(machines, short_waits):
    _tree(machines)
    machines.machines.slow.add("home")
    told = _detail(_add(machines))
    assert (told["params"]["why"], told["params"]["sent"]) == ("slow", True)
    assert MAYBE_WRITTEN in told["message"] and NOT_WRITTEN not in told["message"]


def test_an_error_with_no_reason_is_told_with_its_number(machines):
    ids = _tree(machines)
    for status in (500, 502):
        machines.machines.failing["home"] = status
        for told in (_detail(_show(machines, ids)), _detail(_add(machines))):
            assert (told["code"], told["params"]["why"], told["params"]["status"]) == ("deck_book_unreachable", "error", status)
        read = machines.client.get("/deck/mine", params=TAB)
        assert read.status_code == 200, read.text
        assert [(one["why"], one["status"]) for one in read.json()["unreachable_books"]] == [("error", status)]


def test_what_the_other_machine_says_why_it_refused_is_answered_as_it_was(machines):
    _tree(machines)
    refused = machines.client.get("/deck/items/personal/999999", params=TAB)
    assert refused.status_code != 503 and refused.json()["detail"]["code"] != "deck_book_unreachable", refused.text


def test_a_read_waits_as_long_as_a_list_of_tabs_and_a_write_longer(machines):
    ids = _tree(machines)
    machines.machines.waits.clear()
    assert _show(machines, ids).status_code == 200
    assert machines.machines.waits == [("POST", relay_send.PEER_LIST_TIMEOUT_SEC)]
    machines.machines.waits.clear()
    assert _add(machines).status_code == 200
    assert machines.machines.waits[0] == ("POST", relay_send.RELAY_TIMEOUT_SEC)


@pytest.mark.parametrize("error, asked", [("no_answer", True), ("http_500", True), ("unreachable", False), ("http_502", False)])
def test_a_machine_the_watch_found_there_but_not_answering_is_asked_all_the_same(machines, error, asked):
    ids = _tree(machines)
    peer_health_store.update("home", lambda previous: {"ok": False, "since": "2026-12-23T01:00:00+00:00", "last_error": error, "tailnet": {"online": True, "last_seen": None}})
    calls = len(machines.machines.calls)
    answer = _show(machines, ids)
    assert (answer.status_code == 200, len(machines.machines.calls) > calls) == (asked, asked), answer.text


def test_a_connection_dropped_before_the_wait_ran_out_is_a_stopped_backend(machines):
    ids = _tree(machines)
    machines.machines.cutting.add("home")
    told = _detail(_show(machines, ids))
    assert (told["params"]["why"], told["params"]["sent"]) == ("backend_stopped", True)


@pytest.mark.parametrize("path", ["/deck/operator/your-turn", "/deck/operator/items"])
def test_the_screens_whole_read_waits_for_a_slow_machine_once(machines, short_waits, path):
    _tree(machines)
    machines.machines.slow.add("home")
    machines.machines.waits.clear()
    read = machines.screen.get(path)
    assert read.status_code == 200, read.text
    assert [(one["book"], one["why"]) for one in read.json()["unreachable_books"]] == [("personal", "slow")]
    assert read.json()["peer_down"]["home"]["reason"] == "slow"
    assert len(machines.machines.waits) == 1
