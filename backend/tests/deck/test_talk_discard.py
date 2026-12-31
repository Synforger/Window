"""The operator takes away words that are not known to be in a tab, without sending them again: they leave the talk of the row and "your turn" with its count.
Words that arrived or are on their way are refused, and of a press of "send again" and one of "delete" that meet, only one takes."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from backend.deck.doors import talk_delivery, talk_sending
from backend.tests.deck.deck_env import deck_env, make_tree  # noqa: F401
from backend.tests.deck.talk_env import records, settle  # noqa: F401
from backend.tests.deck.test_talk_outbox import WORDS, Gate, _again, _refuse, _send, _talks, _task, _turn, _typed_words


def _delete(env, row: int, talk: int):
    return env.screen.post(f"/deck/operator/items/personal/{row}/talks/{talk}/discard")


def _unsent_words(env, records, monkeypatch, error: Exception) -> tuple[int, int, object]:
    """Words of a row whose typing was refused with `error`; the typing works again after it. → the row, the talk and the typing."""
    row = _task(env)
    typing = talk_delivery.deliver_or_keep
    _refuse(monkeypatch, error)
    talk = _send(env, records, row).json()["talk"]
    settle(env)
    monkeypatch.setattr(talk_delivery, "deliver_or_keep", typing)
    return row, talk, typing


NOT_READY = HTTPException(409, {"code": "agent_message_receiver_not_ready", "message": "no"})


@pytest.mark.parametrize("error", [NOT_READY, HTTPException(500, "boom")], ids=["failed", "unsure"])
def test_deleted_words_leave_the_talk_and_your_turn_and_its_count(deck_env, records, monkeypatch, error):
    row, talk, _ = _unsent_words(deck_env, records, monkeypatch, error)
    before = _turn(deck_env)
    assert [line["words"] for line in before["unsent"]] == [WORDS]
    deleted = _delete(deck_env, row, talk)
    assert (deleted.status_code, deleted.json()) == (200, {"ok": True})
    after = _turn(deck_env)
    assert after["unsent"] == [] and after["count"] == before["count"] - 1
    assert _talks(deck_env, row) == [] and _typed_words(deck_env) == []
    assert _delete(deck_env, row, talk).status_code == 404
    assert _again(deck_env, row, talk).status_code == 404


def test_words_on_their_way_or_arrived_are_not_deleted(deck_env, records, monkeypatch):
    row = _task(deck_env)
    gate = Gate(monkeypatch)
    talk = _send(deck_env, records, row).json()["talk"]
    on_the_way = _delete(deck_env, row, talk)
    assert (on_the_way.status_code, on_the_way.json()["detail"]["code"]) == (409, "deck_talk_not_unsent")
    gate.opened.set()
    settle(deck_env)
    arrived = _delete(deck_env, row, talk)
    assert (arrived.status_code, arrived.json()["detail"]["code"]) == (409, "deck_talk_not_unsent")
    assert [found["state"] for found in _talks(deck_env, row)] == ["waiting"]


def test_a_talk_of_another_row_and_a_call_of_a_tab_delete_nothing(deck_env, records, monkeypatch):
    row, talk, _ = _unsent_words(deck_env, records, monkeypatch, NOT_READY)
    assert _delete(deck_env, row + 1000, talk).status_code == 404
    assert deck_env.public.post(f"/deck/operator/items/personal/{row}/talks/{talk}/discard").status_code == 403
    assert [found["words"] for found in _talks(deck_env, row)] == [WORDS]


def test_words_deleted_while_they_are_being_sent_again_are_not_typed(deck_env, records, monkeypatch):
    row, talk, _ = _unsent_words(deck_env, records, monkeypatch, NOT_READY)
    find = talk_sending.WordRoute.find

    async def delete_meanwhile(route):
        found = await find(route)
        assert talk_sending.talk_service.discard(route.database, row, talk) is True
        return found

    monkeypatch.setattr(talk_sending.WordRoute, "find", delete_meanwhile)
    again = _again(deck_env, row, talk)
    assert again.status_code == 409, again.text
    settle(deck_env)
    assert _typed_words(deck_env) == [] and _talks(deck_env, row) == []


def test_words_taken_by_a_second_sending_are_not_deleted_and_are_typed_once(deck_env, records, monkeypatch):
    row, talk, _ = _unsent_words(deck_env, records, monkeypatch, NOT_READY)
    gate = Gate(monkeypatch)
    assert _again(deck_env, row, talk).status_code == 200
    assert _delete(deck_env, row, talk).status_code == 409
    gate.opened.set()
    settle(deck_env)
    assert len(_typed_words(deck_env)) == 1 and [found["state"] for found in _talks(deck_env, row)] == ["waiting"]
