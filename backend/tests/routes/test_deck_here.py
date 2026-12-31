"""The screen reads this machine's own books first (`here`): no other machine is asked, so one that is slow to answer holds nothing back, and the answer says what the whole
read would add."""
from __future__ import annotations

import asyncio
import time

import pytest

from backend.deck.doors import peer_books
from backend.tests.deck.deck_env import ask_decision, deck_env, make_tree  # noqa: F401
from backend.tests.routes.test_deck_peer_routes import machines  # noqa: F401

SLOW_SEC = 5.0
LIMIT_SEC = 1.0


@pytest.fixture
def slow_machine(machines, monkeypatch):  # noqa: F811
    """The other machine takes `SLOW_SEC` to answer anything about its Deck."""
    read = peer_books.read
    asked: list[str] = []

    async def late(path: str):
        asked.append(path)
        await asyncio.sleep(SLOW_SEC)
        return await read(path)

    monkeypatch.setattr(peer_books, "read", late)
    machines.asked = asked
    return machines


def _asked_row(env) -> int:
    ids = make_tree(env)
    return ask_decision(env, {"title": "Where?", "due": "2099-12-01", "recommendation": "yes", "candidates": ["yes", "no"], "done_condition": "decided",
                              "conclusion": "one sentence"}, project=ids["project"]).json()["item"]["id"]


def test_this_machines_rows_come_within_a_second_of_a_machine_that_takes_five(slow_machine):
    asked = _asked_row(slow_machine)
    for path in ("/deck/operator/your-turn", "/deck/operator/items"):
        started = time.monotonic()
        answer = slow_machine.screen.get(path, params={"here": "true"}).json()
        assert time.monotonic() - started < LIMIT_SEC
        assert answer["elsewhere"] == {"machines": ["company"], "books": []}
        assert "peer_machines" not in answer, "nothing is said of a machine that was not asked"
    turn = slow_machine.screen.get("/deck/operator/your-turn", params={"here": "true"}).json()
    assert [entry["item"]["id"] for entry in turn["open"]] == [asked]
    assert slow_machine.asked == []


def test_the_whole_read_is_as_it_was(machines):  # noqa: F811
    _asked_row(machines)
    turn = machines.screen.get("/deck/operator/your-turn").json()
    assert "elsewhere" not in turn and turn["peer_machines"] == ["company"]
    assert [entry["item"].get("machine") for entry in turn["open"]] == [None, "company"]
