"""The talks of a row: each sentence of the operator's that was given to a tab is kept in the book with the one answer of that tab, which the
backend takes at the end of the turn that read the sentence. The tab does nothing for it, the guard judges the answer before it is written, and the
talks are behind the doors of the screen only."""
from __future__ import annotations

import asyncio
import logging
import threading

from backend.deck.doors import guard_commands, talk_delivery, talk_record, talk_replies
from backend.deck.service import talk_service
from backend.deck.store import talk_waits
from backend.routes import hooks
from backend.tests.deck.deck_env import deck_env, make_tree  # noqa: F401
from backend.tests.deck.talk_env import (interrupted, records, said, stop, sweep, tool_call, tool_result,  # noqa: F401
                                         queued, user)

WORDS = "what is this about"
SECRET = "the-reply-that-must-not-be-logged"


def _task(env, counterpart: str | None = "ses_client") -> int:
    task = make_tree(env)["task"]
    if counterpart is not None:
        moved = env.screen.patch(f"/deck/operator/items/personal/{task}", json={"changes": {"counterpart_tab": counterpart}})
        assert moved.status_code == 200, moved.text
    return task


def _send(env, records, row: int, text: str = WORDS) -> dict:
    """The words written in the sheet and sent; the row the typing leaves is written into the record by the test."""
    records.open("ses_client")
    sent = env.screen.post(f"/deck/operator/items/personal/{row}/message", json={"text": text})
    assert sent.status_code == 200, sent.text
    return sent.json()


def _talks(env, row: int, book: str = "personal") -> list[dict]:
    found = env.screen.get(f"/deck/operator/items/{book}/{row}/talks")
    assert found.status_code == 200, found.text
    return found.json()["talks"]


def _typed(env) -> str:
    """The last words of the sheet typed into a tab (a notice of Deck may be typed after them)."""
    return next(text for _, text in reversed(env.typed) if "<operator-said>" in text)


def _answered(env, records, text: str = "it is the map") -> None:
    records.write("ses_client", user(_typed(env)), said(text))
    stop(env, "ses_client", text)


def test_words_sent_from_the_sheet_are_kept_and_the_answer_of_the_turn_that_read_them_is_written(deck_env, records):
    row = _task(deck_env)
    sent = _send(deck_env, records, row, f"  {WORDS}  ")
    assert (sent["tab"], sent["tab_name"], sent["kept"]) == ("ses_client", "client", False)
    [talk] = _talks(deck_env, row)
    assert (talk["id"], talk["words"], talk["via"], talk["tab"], talk["tab_name"], talk["state"], talk["reply"], talk["replied_at"]) == (
        sent["talk"], WORDS, "sheet", "ses_client", "client", "waiting", None, None)
    _answered(deck_env, records)
    [talk] = _talks(deck_env, row)
    assert (talk["state"], talk["reply"]) == ("answered", "it is the map") and talk["replied_at"]
    stop(deck_env, "ses_client", "a later answer")
    assert _talks(deck_env, row)[0]["reply"] == "it is the map"


def test_talks_are_listed_oldest_first_and_only_a_task_or_a_request_has_them(deck_env, records):
    row = _task(deck_env)
    _send(deck_env, records, row, "first")
    _send(deck_env, records, row, "second")
    assert [talk["words"] for talk in _talks(deck_env, row)] == ["first", "second"]
    project = next(item["id"] for book in deck_env.screen.get("/deck/operator/items").json()["books"] for item in book["items"] if item["level"] == "project")
    sent = deck_env.screen.post(f"/deck/operator/items/personal/{project}/message", json={"text": "x"})
    assert sent.status_code == 200 and sent.json()["talk"] is None and _talks(deck_env, project) == []
    kept = deck_env.screen.post(f"/deck/operator/items/personal/{project}/talks", json={"text": "x", "tab": "ses_client"})
    assert (kept.status_code, kept.json()["detail"]["code"]) == (409, "deck_no_talks")
    assert deck_env.screen.get("/deck/operator/items/personal/999/talks").json()["detail"]["code"] == "deck_not_found"


def test_the_answer_of_a_turn_that_ran_when_the_words_were_sent_is_not_taken(deck_env, records):
    row = _task(deck_env)
    records.write("ses_client", user("earlier work"), tool_call())
    _send(deck_env, records, row)
    records.write("ses_client", tool_result(), said("done with the earlier work"))
    stop(deck_env, "ses_client", "done with the earlier work")
    assert _talks(deck_env, row)[0]["state"] == "waiting"
    records.write("ses_client", user(_typed(deck_env)), said("about your question"))
    stop(deck_env, "ses_client", "about your question")
    assert _talks(deck_env, row)[0]["reply"] == "about your question"


def test_words_read_in_the_middle_of_a_turn_take_the_last_answer_of_that_turn(deck_env, records):
    row = _task(deck_env)
    records.write("ses_client", user("earlier work"), tool_call())
    _send(deck_env, records, row)
    records.write("ses_client", queued(_typed(deck_env)), tool_result(), said("both done"))
    stop(deck_env, "ses_client", "both done")
    assert _talks(deck_env, row)[0]["reply"] == "both done"


def test_a_warm_turn_and_an_answer_the_language_check_drops_are_not_copied(deck_env, records, monkeypatch):
    row = _task(deck_env)
    _send(deck_env, records, row)
    records.write("ses_client", user(_typed(deck_env)), said("only english"))
    monkeypatch.setattr(hooks, "foreign_prose", lambda text, language: True)
    assert stop(deck_env, "ses_client", "only english")["held"] == "foreign_prose"
    assert _talks(deck_env, row)[0]["state"] == "waiting"
    monkeypatch.setattr(hooks, "foreign_prose", lambda text, language: False)
    monkeypatch.setattr(hooks.warm_mark, "remove", lambda tab_id: 1.0)

    async def noted(tab_id, at) -> None:
        return None

    monkeypatch.setattr(hooks.warm_patrol, "note_answered", noted)
    assert stop(deck_env, "ses_client", "warm")["held"] == "cache_warm"
    assert _talks(deck_env, row)[0]["state"] == "waiting"


def test_a_hook_is_not_stopped_by_a_fault_of_the_pickup(deck_env, records, monkeypatch):
    def broken(tab_id):
        raise OSError("no disk")

    monkeypatch.setattr(talk_waits, "of_tab", broken)
    assert stop(deck_env, "ses_client", "x")["pushed"] == "Stop"


def test_an_empty_answer_is_told_to_be_in_the_tabs_conversation(deck_env, records):
    row = _task(deck_env)
    _send(deck_env, records, row)
    records.write("ses_client", user(_typed(deck_env)))
    stop(deck_env, "ses_client", "")
    assert (_talks(deck_env, row)[0]["state"], _talks(deck_env, row)[0]["reply"]) == ("elsewhere", None)


def _book_bytes(env) -> bytes:
    return b"".join(path.read_bytes() for path in (env.root / "state").glob("personal.sqlite*"))


def test_an_answer_the_guard_refuses_or_cannot_judge_is_dropped_and_is_in_no_log_and_no_file(deck_env, records, caplog):
    caplog.set_level(logging.DEBUG)
    for status in (1, 2):
        row = _task(deck_env)
        _send(deck_env, records, row)
        deck_env.guard.answer(write={"status": status, "reason": "a word of the boundary"})
        _answered(deck_env, records, SECRET)
        [talk] = _talks(deck_env, row)
        assert (talk["state"], talk["reply"]) == ("elsewhere", None)
        deck_env.guard.answer(write={"status": 0})
    assert SECRET not in caplog.text and SECRET.encode() not in _book_bytes(deck_env)
    assert not [path for path in talk_waits.waits_dir().glob("*") if SECRET in path.read_text(encoding="utf-8")]
    assert any(SECRET in call["text"] for call in deck_env.guard.calls("write")), "the answer was judged"


def test_with_no_command_to_judge_by_the_answer_is_not_copied_and_a_row_is_written_as_before(deck_env, records, monkeypatch):
    row = _task(deck_env)
    _send(deck_env, records, row)
    deck_env.guard.configure(deck_write_check=None)
    monkeypatch.setattr(guard_commands, "PEERS_SCRIPT", deck_env.root / "no-such-peers.py")
    _answered(deck_env, records)
    assert (_talks(deck_env, row)[0]["state"], _talks(deck_env, row)[0]["reply"]) == ("elsewhere", None)
    noted = deck_env.client.patch(f"/deck/items/personal/{row}", json={"tab": "ses_deck", "changes": {"description": "still written"}})
    assert noted.status_code == 200, noted.text


def test_a_turn_broken_off_or_followed_with_no_stop_is_told_to_be_in_the_tabs_conversation(deck_env, records):
    escaped = _task(deck_env)
    _send(deck_env, records, escaped, "one")
    records.write("ses_client", user(_typed(deck_env)), said("working", stop="tool_use"), interrupted())
    sweep(deck_env)
    assert _talks(deck_env, escaped)[0]["state"] == "elsewhere"
    lost = _task(deck_env)
    _send(deck_env, records, lost, "two")
    records.write("ses_client", user(_typed(deck_env)), said("answered while the backend was away"), user("the next thing"), said("about the next"))
    stop(deck_env, "ses_client", "about the next")
    assert (_talks(deck_env, lost)[0]["state"], _talks(deck_env, lost)[0]["reply"]) == ("elsewhere", None)


def test_a_tab_that_was_closed_or_that_changed_its_conversation_leaves_the_talk_answered_elsewhere(deck_env, records):
    swapped = _task(deck_env)
    _send(deck_env, records, swapped, "one")
    sweep(deck_env)
    assert _talks(deck_env, swapped)[0]["state"] == "waiting"
    records.open("ses_client", "conversation-2")
    sweep(deck_env)
    assert _talks(deck_env, swapped)[0]["state"] == "elsewhere"
    closed = _task(deck_env)
    _send(deck_env, records, closed, "two")
    del deck_env.tabs["ses_client"]
    assert _talks(deck_env, closed)[0]["state"] == "elsewhere", "the list looks before it answers"


def test_a_wait_outlives_a_restart_and_one_whose_judgement_the_restart_cut_is_given_up(deck_env, records):
    row = _task(deck_env)
    _send(deck_env, records, row)
    talk_replies.forget_in_flight()
    _answered(deck_env, records, "after the restart")
    assert _talks(deck_env, row)[0]["reply"] == "after the restart"
    cut = _task(deck_env)
    _send(deck_env, records, cut)
    [wait] = talk_waits.all_waits()
    wait.claimed = True
    talk_waits.keep(wait)
    sweep(deck_env)
    assert _talks(deck_env, cut)[0]["state"] == "elsewhere" and talk_waits.all_waits() == []


def test_words_that_were_not_delivered_leave_no_talk_and_words_that_may_have_been_do(deck_env, records, monkeypatch):
    from fastapi import HTTPException  # noqa: PLC0415

    row = _task(deck_env)
    records.open("ses_client")

    async def refused(tab_id, text):
        raise HTTPException(409, {"code": "agent_message_receiver_not_ready", "message": "no"})

    monkeypatch.setattr(talk_delivery, "deliver_or_keep", refused)
    sent = deck_env.screen.post(f"/deck/operator/items/personal/{row}/message", json={"text": WORDS})
    assert sent.status_code == 409 and _talks(deck_env, row) == [] and talk_waits.all_waits() == []

    async def unconfirmed(tab_id, text):
        raise HTTPException(500, {"code": "agent_message_unconfirmed", "message": "maybe"})

    monkeypatch.setattr(talk_delivery, "deliver_or_keep", unconfirmed)
    assert deck_env.screen.post(f"/deck/operator/items/personal/{row}/message", json={"text": WORDS}).status_code == 500
    assert [talk["state"] for talk in _talks(deck_env, row)] == ["waiting"]


# --- the look of the patrol ---


def _is_on_the_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _spy_reads(monkeypatch) -> list[bool]:
    """Every read of a record from now on, each as whether it ran on the event loop."""
    reads: list[bool] = []
    read = talk_record.rows_since

    def spy(tab_id: str, since: float) -> list[dict]:
        reads.append(_is_on_the_loop())
        return read(tab_id, since)

    monkeypatch.setattr(talk_record, "rows_since", spy)
    return reads


def test_the_patrol_reads_a_record_off_the_event_loop_and_not_again_while_it_is_unchanged(deck_env, records, monkeypatch):
    row = _task(deck_env)
    _send(deck_env, records, row)
    records.write("ses_client", user("unrelated"))
    reads = _spy_reads(monkeypatch)
    sweep(deck_env)
    sweep(deck_env)
    _talks(deck_env, row)
    assert reads == [False]
    records.write("ses_client", said("more"))
    sweep(deck_env)
    assert reads == [False, False]


def test_a_wait_the_stop_takes_while_the_patrol_reads_its_record_is_left_to_the_stop(deck_env, records, monkeypatch):
    row = _task(deck_env)
    _send(deck_env, records, row)
    records.write("ses_client", user(_typed(deck_env)), said("working", stop="tool_use"))
    read = talk_record.rows_since
    reading, taken = threading.Event(), threading.Event()
    calls: list[int] = []

    def slow_first(tab_id: str, since: float) -> list[dict]:
        calls.append(1)
        if len(calls) > 1:
            return read(tab_id, since)
        reading.set()
        taken.wait(2)
        return [*read(tab_id, since), interrupted()]     # what the patrol sees would end the talk

    monkeypatch.setattr(talk_record, "rows_since", slow_first)

    async def run() -> None:
        looking = asyncio.create_task(talk_replies.sweep())
        await asyncio.to_thread(reading.wait, 2)
        talk_replies.turn_ended("ses_client", "the answer of the turn")
        taken.set()
        await looking
        await talk_replies.settled()

    deck_env.client.portal.call(run)
    assert (_talks(deck_env, row)[0]["state"], _talks(deck_env, row)[0]["reply"]) == ("answered", "the answer of the turn")


def test_the_list_of_a_row_looks_at_the_waits_of_that_row_only(deck_env, records, monkeypatch):
    first = _task(deck_env)
    _send(deck_env, records, first)
    second = _task(deck_env)
    _send(deck_env, records, second)
    del deck_env.tabs["ses_client"]
    assert _talks(deck_env, second)[0]["state"] == "elsewhere"
    assert [wait.item for wait in talk_waits.all_waits()] == [first]


def test_a_talk_whose_wait_was_lost_is_answered_elsewhere_once_it_is_too_old(deck_env, records, monkeypatch):
    row = _task(deck_env)
    _send(deck_env, records, row)
    for wait in talk_waits.all_waits():
        talk_waits.remove(wait.key)
    assert _talks(deck_env, row)[0]["state"] == "waiting"
    monkeypatch.setattr(talk_replies, "WAIT_KEPT_SEC", -1.0)
    assert _talks(deck_env, row)[0]["state"] == "elsewhere"


def test_the_talks_are_written_off_the_event_loop(deck_env, records, monkeypatch):
    row = _task(deck_env)
    on_loop: list[tuple[str, bool]] = []
    for name in ("keep", "place", "drop", "finish"):
        write = getattr(talk_service, name)

        def spy(*args, _write=write, _name=name, **kwargs):
            on_loop.append((_name, _is_on_the_loop()))
            return _write(*args, **kwargs)

        monkeypatch.setattr(talk_service, name, spy)
    _send(deck_env, records, row)
    assert _keep(deck_env, row).status_code == 200
    assert {name for name, _ in on_loop} >= {"keep", "place"} and not any(found for _, found in on_loop)


# --- words sent in the chat ---

CHAT = "About \"Task\": what is this"


def _keep(env, row: int, text: str = CHAT, tab: str = "ses_client"):
    return env.screen.post(f"/deck/operator/items/personal/{row}/talks", json={"text": text, "tab": tab})


def test_words_sent_in_the_chat_are_kept_without_sending_and_take_the_answer_of_their_turn(deck_env, records):
    row = _task(deck_env)
    records.open("ses_client")
    kept = _keep(deck_env, row)
    assert kept.status_code == 200 and deck_env.typed == []
    [talk] = _talks(deck_env, row)
    assert (talk["id"], talk["words"], talk["via"], talk["tab_name"], talk["state"]) == (kept.json()["talk"], CHAT, "chat", "client", "waiting")
    records.write("ses_client", user(CHAT), said("it is this"))
    stop(deck_env, "ses_client", "it is this")
    assert _talks(deck_env, row)[0]["reply"] == "it is this"


def test_a_keeping_that_comes_after_its_turn_is_over_reads_the_answer_from_the_record(deck_env, records):
    row = _task(deck_env)
    records.write("ses_client", user(CHAT), said("already answered"))
    assert _keep(deck_env, row).status_code == 200
    sweep(deck_env)
    assert (_talks(deck_env, row)[0]["state"], _talks(deck_env, row)[0]["reply"]) == ("answered", "already answered")
    records.write("ses_client", user("other words"), said("other answer"))
    assert _keep(deck_env, row, "other words").status_code == 200
    records.write("ses_client", user("and more"), said("more"))
    sweep(deck_env)
    assert _talks(deck_env, row)[1]["reply"] == "other answer"


def test_words_of_the_chat_the_guard_refuses_and_a_tab_that_is_not_there_keep_no_talk(deck_env, records):
    row = _task(deck_env)
    deck_env.guard.answer(write={"status": 1, "reason": "a word of the boundary"})
    refused = _keep(deck_env, row)
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "deck_refused") and _talks(deck_env, row) == []
    deck_env.guard.answer(write={"status": 0})
    assert _keep(deck_env, row, tab="ses_gone").json()["detail"]["code"] == "deck_tab_gone"
    assert _keep(deck_env, row, " ").json()["detail"]["code"] == "deck_message_empty"
    assert _talks(deck_env, row) == []


def test_words_of_the_sheet_to_a_tab_of_this_machine_are_not_judged(deck_env, records):
    row = _task(deck_env)
    deck_env.guard.answer(write={"status": 1, "reason": "a word of the boundary"})
    assert _send(deck_env, records, row)["talk"]


def test_the_talks_are_behind_the_screens_doors_only(deck_env, records):
    row = _task(deck_env)
    _send(deck_env, records, row, "only for the screen")
    _answered(deck_env, records, "nor for a tab")
    assert deck_env.public.get(f"/deck/operator/items/personal/{row}/talks").status_code == 403
    assert deck_env.public.post(f"/deck/operator/items/personal/{row}/talks", json={"text": "x", "tab": "ses_client"}).status_code == 403
    for path in (f"/deck/items/personal/{row}", f"/deck/items/personal/{row}/record"):
        told = deck_env.client.get(path, params={"tab": "ses_deck"})
        assert told.status_code == 200, told.text
        assert "only for the screen" not in told.text and "nor for a tab" not in told.text
    assert deck_env.client.get(f"/deck/items/personal/{row}/talks", params={"tab": "ses_deck"}).status_code == 404
