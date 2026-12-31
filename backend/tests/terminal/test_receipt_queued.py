"""A message that comes before Claude has begun its answer is queued by a row without its words: the sender is told it is
in the queue when the row can be no other message's (`terminal/receipt.py`, `terminal/typed_bodies.py`). The send is the
real one; the keys, the input box and the record are made up."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import backend.routes.agent_messages as am
import backend.terminal.confirm as confirm
import backend.terminal.first_message as first_message
import backend.terminal.receipt as receipt
import backend.terminal.routes as routes
from backend.terminal import typed_bodies
from backend.terminal.receipt import Stage, Taken
from backend.tests.async_run import run
from backend.tests.cli.tabs_harness import backend, family, tabs  # noqa: F401 (= the fixtures)

SID = "ses_queued"
TEXT = ("Message from another session, relayed by the client (the operator did not type this):\n"
        "<agent-message from=\"ses_a\" session=\"ses_a\">\nPlease look at the parser.\n</agent-message>")
EARLIER = TEXT.replace("Please look at the parser.", "Cancel the build.")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class _Desk(SimpleNamespace):
    """The tab as the send and its check see it: the record, what typing a text does to it, and the input box."""

    def write(self, row: dict) -> None:
        with self.record.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"timestamp": _now(), **row}) + "\n")

    def queued_without_words(self, _text: str = "") -> None:
        self.write({"type": "queue-operation", "operation": "enqueue", "sessionId": "s"})

    def prompt(self, text: str) -> None:
        self.write({"type": "user", "message": {"role": "user", "content": text}})


@pytest.fixture
def desk(monkeypatch, tmp_path):
    """`typing` is what the record gets as a text is typed; `box` what the input box shows until it is wiped."""
    record = tmp_path / "r.jsonl"
    record.write_text("", encoding="utf-8")
    tab = _Desk(record=record, box="")
    tab.typing = tab.queued_without_words

    async def typed(_session_id, text, **_options) -> bool:
        tab.typing(text)
        return True

    async def none(*_args, **_options) -> None:
        return None

    async def ready(_session_id) -> bool:
        return True

    def wipe(_session_id) -> None:
        tab.box = ""

    monkeypatch.setattr(routes, "send_text_two_stage", typed)
    monkeypatch.setattr(routes, "_require_session", lambda _sid: None)
    monkeypatch.setattr(routes, "launch_with_first_message", none)
    monkeypatch.setattr(routes, "wait_ready", ready)
    monkeypatch.setattr(routes, "_send_locks", {})
    monkeypatch.setattr(routes, "stream_states", {})
    for module in (routes, receipt, confirm):
        monkeypatch.setattr(module, "jsonl_path_for_session", lambda _sid: record)
    monkeypatch.setattr(receipt, "read_input_box", lambda _sid: tab.box)
    monkeypatch.setattr(receipt, "tmux_send_keys", lambda *_args, **_options: True)
    monkeypatch.setattr(receipt, "wipe_input_line", wipe)
    monkeypatch.setattr(confirm, "CONFIRM_TIMEOUT_SEC", 0.05)
    monkeypatch.setattr(receipt, "CONFIRM_TIMEOUT_SEC", 0.0)
    monkeypatch.setattr(receipt, "TAKEN_WAIT_SEC", 0.1)
    monkeypatch.setattr(receipt, "ENTER_AGAIN_SEC", 0.1)
    # long enough that two sends of one test stay within it on a loaded machine
    monkeypatch.setattr(receipt, "CONFIRM_TOTAL_SEC", 3.0)
    monkeypatch.setattr(typed_bodies, "_typed", {})
    monkeypatch.delenv("CPC_E2E", raising=False)
    return tab


def _deliver(text: str = TEXT) -> dict:
    return run(am.deliver_message(SID, text, False))


def _refused(text: str = TEXT) -> str:
    with pytest.raises(HTTPException) as error:
        _deliver(text)
    return error.value.detail["code"]


def test_a_text_queued_without_its_words_is_said_to_be_in_the_queue(desk):
    answer = _deliver()
    assert (answer["ok"], answer["in_claude_queue"]) == (True, True)
    assert "pos" not in answer and "record" not in answer


def test_with_no_such_row_the_answer_is_as_before(desk):
    desk.typing = lambda _text: None
    assert _refused() == "agent_message_unconfirmed"


def test_with_an_input_box_that_cannot_be_read_the_answer_is_as_before(desk):
    desk.box = None
    assert _refused() == "agent_message_unconfirmed"


def test_a_text_that_waits_in_the_input_is_wiped_as_before(desk):
    desk.box = TEXT
    assert _refused() == "agent_message_receiver_not_ready"


def test_two_rows_without_words_do_not_say_which_is_whose(desk):
    desk.typing = lambda _text: (desk.queued_without_words(), desk.queued_without_words())
    assert _refused() == "agent_message_unconfirmed"


def test_the_row_of_the_message_itself_wins(desk):
    def queued_then_taken(text):
        desk.queued_without_words()
        asyncio.get_running_loop().call_later(0.08, desk.prompt, text)
    desk.typing = queued_then_taken
    assert "in_claude_queue" not in _deliver()


def test_a_body_typed_after_it_makes_the_row_nobody_s(desk):
    def queued_then_another(_text):
        desk.queued_without_words()
        asyncio.get_running_loop().call_later(0.02, typed_bodies.note, SID)
    desk.typing = queued_then_another
    assert _refused() == "agent_message_unconfirmed"


def test_an_earlier_body_whose_row_never_came_makes_the_row_nobody_s(desk):
    typed_bodies.note(SID)
    assert _refused() == "agent_message_unconfirmed"


def test_an_earlier_body_whose_own_row_came_does_not(desk):
    desk.typing = desk.prompt
    _deliver(EARLIER)
    desk.typing = desk.queued_without_words
    assert _deliver()["in_claude_queue"] is True


def test_an_earlier_body_queued_without_words_does_not_once_it_was_said(desk):
    _deliver(EARLIER)
    assert _deliver()["in_claude_queue"] is True


def test_a_body_typed_longer_ago_than_the_check_lasts_does_not_count(desk):
    typed_bodies._typed[SID] = [time.time() - 100]
    assert _deliver()["in_claude_queue"] is True


def test_the_sender_of_a_text_held_for_a_launch_is_told_it_is_in_the_queue(monkeypatch):
    async def never(*_args, **_options) -> bool:
        await asyncio.sleep(60)
        return False

    monkeypatch.setattr(receipt, "wait_text_row", never)
    monkeypatch.setattr(receipt, "SCREEN_LOOK_SEC", 0.01)
    monkeypatch.setattr(first_message, "_queued_in_claude", type(first_message._queued_in_claude)(["held-1"]))
    taken = run(receipt._taken_by_launch(SID, None, 0, TEXT, {"ok": True, "launched": True, "hold_id": "held-1"}))
    assert taken.stage and taken.result["in_claude_queue"] is True


def test_the_typing_of_a_held_text_notes_that_it_was_queued(monkeypatch):
    item = first_message._Held(TEXT, None, None, "held-2")
    told: list = []

    async def screen(_sid) -> bool:
        return True

    async def queued(*_args, **_options) -> Taken:
        return Taken(Stage.DELIVERED, {"ok": True, "in_claude_queue": True})

    monkeypatch.setattr(receipt, "wait_for_claude_screen", screen)
    monkeypatch.setattr(receipt, "deliver_to_woken", queued)
    monkeypatch.setattr(first_message, "_held", {SID: [item]})
    monkeypatch.setattr(first_message, "_queued_in_claude", type(first_message._queued_in_claude)())
    monkeypatch.setattr(first_message, "_tell_not_taken", lambda *args: told.append(args))
    run(first_message._type_held(SID))
    assert first_message.queued_in_claude("held-2") and told == []


def test_send_says_the_receiver_reads_it_after_its_answer(family):
    family.backend.answers["send-body"] = {"in_claude_queue": True}
    body = family.work / "body.md"
    body.write_text("the build is out", encoding="utf-8")
    assert family.run("send", "ses_a", str(body)) == 0
    assert "列に入りました: " in family.out and "その返事が終わったら読みます" in family.out
    assert "届きました" not in family.out
