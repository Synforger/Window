"""Which texts of a conversation record are still in the claude's queue when the tab is moved (`accounts/queued_words.py`):
what is kept to be typed on the other account, and what is not typed again.
"""
from __future__ import annotations

from backend.account_hold.hold_envelope import continue_envelope, is_continue_envelope, stop_envelope
from backend.accounts.queued_words import unread_words


def _enqueue(content: str) -> dict:
    return {"type": "queue-operation", "operation": "enqueue", "content": content}


def _remove(content: str, reason: str = "absorbed_mid_turn") -> dict:
    return {"type": "queue-operation", "operation": "remove", "reason": reason, "content": content}


def _prompt(uuid: str, text: str) -> dict:
    return {"type": "user", "uuid": uuid, "message": {"role": "user", "content": text}}


def _midway(uuid: str, text: str) -> dict:
    return {"type": "attachment", "uuid": uuid, "attachment": {"type": "queued_command", "prompt": text}}


def _said(uuid: str) -> dict:
    return {"type": "assistant", "uuid": uuid, "message": {"content": [{"type": "text", "text": "ok"}]}}


def _unread(rows: list[dict], *carried: str) -> list[str]:
    return unread_words(rows, frozenset(carried), skip=is_continue_envelope)


def test_the_texts_not_read_are_listed_in_order_as_they_were_given():
    envelope = "<agent-message from=\"a\">\nhello\n<operator-said>go</operator-said>\n</agent-message>"
    rows = [_prompt("u1", "start"), _enqueue(f"<pasted_content id=\"1\">\n{envelope}\n</pasted_content id=\"1\">"),
            _enqueue("second"), _said("a1")]
    assert _unread(rows, "u1", "a1") == [envelope, "second"]


def test_a_text_the_carried_conversation_holds_is_not_listed():
    rows = [_prompt("u1", "start"), _enqueue("read midway"), _remove("read midway"), _midway("q1", "read midway"),
            _enqueue("read next"), {"type": "queue-operation", "operation": "dequeue"}, _prompt("u2", "read next"),
            _enqueue("/compact"), _prompt("u3", "<command-name>/compact</command-name>"), _said("a1")]
    assert _unread(rows, "a1") == []                      # also the rows the chain does not hold, before its end


def test_a_text_read_after_the_cut_is_listed():
    rows = [_prompt("u1", "start"), _enqueue("late"), _said("a1"), _remove("late"), _midway("q1", "late")]
    assert _unread(rows, "u1", "a1") == ["late"]


def test_a_short_text_that_a_longer_row_merely_holds_is_listed():
    skill = {**_prompt("m1", "Base directory for this skill. Answer はい when asked."), "isMeta": True}
    rows = [_prompt("u1", "start"), _enqueue("はい"), skill, _midway("q1", "another message that says はい too"), _said("a1")]
    assert _unread(rows, "a1") == ["はい"]


def test_one_row_reads_one_of_two_texts_that_say_the_same():
    rows = [_prompt("u1", "start"), _enqueue("again"), _enqueue("again"), _midway("q1", "again"), _said("a1")]
    assert _unread(rows, "a1") == ["again"]


def test_notices_of_background_work_the_message_to_carry_on_and_texts_taken_back_are_left_out():
    asked = continue_envelope("work", stopped=False)
    rows = [_prompt("u1", "start"), _enqueue("<task-notification>\n<task-id>x</task-id>\n</task-notification>"),
            _enqueue(asked), _enqueue("taken back"), _remove("taken back", "cancelled"),
            _enqueue(stop_envelope("work", "Work"))]
    assert _unread(rows, "u1") == [stop_envelope("work", "Work")]


def test_nothing_is_listed_when_no_row_of_the_record_is_carried():
    assert _unread([_prompt("u1", "start"), _enqueue("waiting")], "other") == []
