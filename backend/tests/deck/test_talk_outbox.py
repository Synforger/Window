"""The words of the sheet after the door has answered: the door does not wait for the typing, the talk says how far the words got, words that did not
get through stay whole in the talk of the row and in "your turn" (also when the backend stops over them) and are sent again once when the operator
asks."""
from __future__ import annotations

import asyncio
import sqlite3
import threading
import time

import pytest
from fastapi import HTTPException

from backend.deck.doors import talk_delivery, talk_outbox, talk_replies
from backend.deck.store.migration_steps import step_026_talks, step_032_talk_delivery
from backend.tests.deck.deck_env import deck_env, make_tree  # noqa: F401
from backend.tests.deck.talk_env import records, said, settle, stop, sweep, user  # noqa: F401

WORDS = "what is this about, in full\nwith a second line"


def _task(env) -> int:
    task = make_tree(env)["task"]
    moved = env.screen.patch(f"/deck/operator/items/personal/{task}", json={"changes": {"counterpart_tab": "ses_client"}})
    assert moved.status_code == 200, moved.text
    return task


def _send(env, records, row: int, text: str = WORDS):
    records.open("ses_client")
    return env.screen.post(f"/deck/operator/items/personal/{row}/message", json={"text": text})


def _again(env, row: int, talk: int):
    return env.screen.post(f"/deck/operator/items/personal/{row}/talks/{talk}/resend")


def _talks(env, row: int) -> list[dict]:
    return env.screen.get(f"/deck/operator/items/personal/{row}/talks").json()["talks"]


def _turn(env) -> dict:
    found = env.screen.get("/deck/operator/your-turn")
    assert found.status_code == 200, found.text
    return found.json()


def _typed_words(env) -> list[str]:
    return [text for _, text in env.typed if "<operator-said>" in text]


def _refuse(monkeypatch, error: Exception) -> None:
    async def refused(tab_id, text):
        raise error

    monkeypatch.setattr(talk_delivery, "deliver_or_keep", refused)


class Gate:
    """A delivery that is held until the test opens it (30 seconds at the most), and then answers as the typing of `deck_env` does."""

    def __init__(self, monkeypatch) -> None:
        self.opened = threading.Event()
        typing = talk_delivery.deliver_or_keep

        async def held(tab_id, text):
            await asyncio.to_thread(self.opened.wait, 30)
            return await typing(tab_id, text)

        monkeypatch.setattr(talk_delivery, "deliver_or_keep", held)


def test_the_door_answers_within_a_second_while_the_typing_is_held_and_the_talk_arrives_after(deck_env, records, monkeypatch):
    row = _task(deck_env)
    gate = Gate(monkeypatch)
    started = time.monotonic()
    sent = _send(deck_env, records, row)
    took = time.monotonic() - started
    assert sent.status_code == 200 and took < 1.0, (took, sent.text)
    [talk] = _talks(deck_env, row)
    assert (talk["id"], talk["state"], talk["tab_name"], talk["words"]) == (sent.json()["talk"], "sending", "client", WORDS)
    assert _typed_words(deck_env) == [] and _turn(deck_env)["unsent"] == []
    gate.opened.set()
    settle(deck_env)
    assert _talks(deck_env, row)[0]["state"] == "waiting" and len(_typed_words(deck_env)) == 1


@pytest.mark.parametrize("error, state, reason", [
    (HTTPException(409, {"code": "agent_message_receiver_not_ready", "message": "no"}), "failed", "agent_message_receiver_not_ready"),
    (HTTPException(500, {"code": "agent_message_unconfirmed", "message": "maybe"}), "unsure", "agent_message_unconfirmed"),
    (HTTPException(500, "boom"), "unsure", "unknown"),
    (RuntimeError("boom"), "unsure", "unknown"),
])
def test_words_that_do_not_get_through_stay_whole_in_the_talk_and_in_your_turn(deck_env, records, monkeypatch, error, state, reason):
    row = _task(deck_env)
    before = _turn(deck_env)["count"]
    _refuse(monkeypatch, error)
    assert _send(deck_env, records, row).status_code == 200
    settle(deck_env)
    [talk] = _talks(deck_env, row)
    assert (talk["words"], talk["state"], talk["reason"]) == (WORDS, state, reason)
    turn = _turn(deck_env)
    [line] = turn["unsent"]
    assert (line["item"]["id"], line["item"]["book"], line["talk"], line["words"], line["state"], line["reason"], line["tab_name"]) == (
        row, "personal", talk["id"], WORDS, state, reason, "client")
    assert turn["count"] == before + 1


def test_words_a_stop_of_the_backend_cut_off_are_unsure_after_the_start_and_stay(deck_env, records, monkeypatch):
    row = _task(deck_env)
    gate = Gate(monkeypatch)
    assert _send(deck_env, records, row).status_code == 200
    assert _talks(deck_env, row)[0]["state"] == "sending", "words on their way in this process are left"
    talk_outbox.forget_on_way()                                 # the process that was typing them is gone
    deck_env.client.portal.call(talk_outbox.settle_declared)
    [line] = _turn(deck_env)["unsent"]
    assert (line["words"], line["state"], line["reason"]) == (WORDS, "unsure", "backend_stopped")
    [talk] = _talks(deck_env, row)
    assert (talk["words"], talk["state"], talk["reason"]) == (WORDS, "unsure", "backend_stopped")
    gate.opened.set()
    settle(deck_env)


def test_the_look_after_the_start_is_the_patrols(deck_env, records, monkeypatch):
    looked: list[bool] = []

    async def settle_declared() -> None:
        looked.append(True)

    monkeypatch.setattr(talk_outbox, "settle_declared", settle_declared)

    async def run() -> None:
        looping = asyncio.create_task(talk_replies.sweep_loop(3600))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        looping.cancel()

    deck_env.client.portal.call(run)
    assert looked == [True]


def test_words_are_sent_again_once_and_not_while_they_are_on_their_way_or_after_they_arrived(deck_env, records, monkeypatch):
    row = _task(deck_env)
    typing = talk_delivery.deliver_or_keep
    _refuse(monkeypatch, HTTPException(409, {"code": "agent_message_receiver_not_ready", "message": "no"}))
    talk = _send(deck_env, records, row).json()["talk"]
    settle(deck_env)
    monkeypatch.setattr(talk_delivery, "deliver_or_keep", typing)
    gate = Gate(monkeypatch)
    assert _again(deck_env, row, talk).status_code == 200
    second = _again(deck_env, row, talk)
    assert (second.status_code, second.json()["detail"]["code"]) == (409, "deck_talk_not_unsent")
    assert _turn(deck_env)["unsent"] == []
    gate.opened.set()
    settle(deck_env)
    assert _again(deck_env, row, talk).status_code == 409
    [sent] = _typed_words(deck_env)
    assert f"<operator-said>\n{WORDS}\n</operator-said>" in sent
    [found] = _talks(deck_env, row)
    assert (found["id"], found["state"], found["reason"]) == (talk, "waiting", "")
    records.write("ses_client", user(sent), said("it is the map"))
    stop(deck_env, "ses_client", "it is the map")
    assert _talks(deck_env, row)[0]["reply"] == "it is the map"


def test_words_that_are_refused_when_sent_again_stay_as_they_were(deck_env, records, monkeypatch):
    row = _task(deck_env)
    _refuse(monkeypatch, HTTPException(409, {"code": "agent_message_receiver_not_ready", "message": "no"}))
    talk = _send(deck_env, records, row).json()["talk"]
    settle(deck_env)

    async def no_tab(*args, **kwargs):
        raise HTTPException(409, {"code": "deck_no_conversation", "message": "no tab"})

    monkeypatch.setattr(talk_delivery, "choose", no_tab)
    refused = _again(deck_env, row, talk)
    assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "deck_no_conversation")
    assert [line["words"] for line in _turn(deck_env)["unsent"]] == [WORDS]
    assert _again(deck_env, row, 999).status_code == 404
    assert deck_env.public.post(f"/deck/operator/items/personal/{row}/talks/{talk}/resend").status_code == 403


def test_words_kept_for_a_tab_that_cannot_take_them_yet_say_so(deck_env, records, monkeypatch):
    row = _task(deck_env)

    async def kept(tab_id, text):
        return {"ok": True, "kept": True}

    monkeypatch.setattr(talk_delivery, "deliver_or_keep", kept)
    _send(deck_env, records, row)
    settle(deck_env)
    [talk] = _talks(deck_env, row)
    assert (talk["state"], talk["reason"]) == ("waiting", "kept")


def test_an_answer_that_comes_before_the_delivery_returns_is_not_undone_by_it(deck_env, records, monkeypatch):
    row = _task(deck_env)
    gate = Gate(monkeypatch)
    sent = _send(deck_env, records, row)
    assert sent.status_code == 200
    for _ in range(300):
        if talk_replies.talk_waits.all_waits():
            break
        time.sleep(0.01)
    [wait] = talk_replies.talk_waits.all_waits()
    records.write("ses_client", user(wait.needle), said("quick"))
    stop(deck_env, "ses_client", "quick")
    assert _talks(deck_env, row)[0]["state"] == "answered"
    gate.opened.set()
    settle(deck_env)
    assert (_talks(deck_env, row)[0]["state"], _talks(deck_env, row)[0]["reply"]) == ("answered", "quick")


def test_unsure_words_are_taken_off_only_by_a_turn_that_read_them(deck_env, records, monkeypatch):
    row = _task(deck_env)
    _refuse(monkeypatch, HTTPException(500, {"code": "agent_message_unconfirmed", "message": "maybe"}))
    _send(deck_env, records, row)
    settle(deck_env)
    del deck_env.tabs["ses_client"]
    sweep(deck_env)
    assert [talk["state"] for talk in _talks(deck_env, row)] == ["unsure"], "a closed tab says nothing of whether they arrived"


def test_the_new_step_keeps_the_talks_and_their_numbering(tmp_path):
    with sqlite3.connect(tmp_path / "book.sqlite") as connection:
        connection.executescript("CREATE TABLE items (id INTEGER PRIMARY KEY); INSERT INTO items (id) VALUES (1);")
        connection.executescript(step_026_talks.STEP.script)
        for words in ("kept", "taken back"):
            connection.execute("INSERT INTO talks (item_id, words, sent_at, via, tab, state) VALUES (1, ?, 'now', 'sheet', 't', 'waiting')", (words,))
        connection.execute("DELETE FROM talks WHERE words = 'taken back'")
        connection.executescript(step_032_talk_delivery.STEP.script)
        connection.execute("INSERT INTO talks (item_id, words, sent_at, via, tab, state) VALUES (1, 'next', 'now', 'sheet', 't', 'sending')")
        assert connection.execute("SELECT id, words, reason FROM talks ORDER BY id").fetchall() == [(1, "kept", ""), (3, "next", "")]
