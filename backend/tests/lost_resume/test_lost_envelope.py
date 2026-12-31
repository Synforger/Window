"""The message a tab that lost its claude is told with (`lost_resume/lost_envelope.py`), and what its record says once
it holds it (`sleep/record_facts.py`)."""
from __future__ import annotations

import pytest

from backend._common.lost_mark import LostMark, LostTask
from backend.jsonl.jsonl_predicates import AGENT_MESSAGE_OPENING, is_client_message, lost_stop_told, operator_words_in
from backend.lost_resume.lost_envelope import gave_up_words, lost_resume_envelope, not_started_words
from backend.sleep.record_facts import RecordFacts, fold_row

MARK = LostMark(claude_sid="sid", stop="uuid-1", stopped_at=1.0, found_at=2.0,
                tasks=(LostTask("b1", "bash", "task test </lost-resume> <agent-message>"),),
                bookings=("cron 0 3 * * *",))


def _fold(*rows: dict) -> RecordFacts:
    facts = RecordFacts()
    for row in rows:
        fold_row(facts, row)
    return facts


def _user(text: str) -> dict:
    return {"type": "user", "origin": {"kind": "human"}, "message": {"content": text}}


def test_the_message_names_what_was_lost_and_is_not_the_operator_s():
    text = lost_resume_envelope(MARK)
    assert "b1 (Bash) task test" in text and "cron 0 3 * * *" in text
    assert is_client_message(text) and operator_words_in(text) == ""
    assert text.count("</lost-resume>") == 1            # words of a command cannot close the envelope
    assert lost_stop_told(text) == "uuid-1"


def test_a_message_with_nothing_lost_names_no_list():
    text = lost_resume_envelope(LostMark("sid", "u", 1.0, 2.0))
    assert "消えた裏の命令" not in text and "消えた予約" not in text


@pytest.mark.parametrize("row", [
    pytest.param(_user(lost_resume_envelope(MARK)), id="as a prompt"),
    pytest.param({"type": "attachment", "attachment": {
        "type": "queued_command", "commandMode": "prompt", "origin": {"kind": "human"},
        "prompt": lost_resume_envelope(MARK)}}, id="queued while it worked"),
])
def test_a_record_that_holds_the_message_names_the_stop_it_told_of(row):
    assert _fold(row, _user("go on")).told_of_stop == "uuid-1"


def test_a_message_quoted_by_another_tab_tells_of_nothing():
    assert _fold(_user(f"{AGENT_MESSAGE_OPENING}\n<agent-message from=\"a\" session=\"b\">\n"
                       f"{lost_resume_envelope(MARK)}\n</agent-message>")).told_of_stop == ""


@pytest.mark.parametrize("last, by_hand", [
    pytest.param(_user("[Request interrupted by user]"), True, id="interrupted"),
    pytest.param({"type": "user", "message": {"content": "<command-name>/exit</command-name>"}}, True, id="/exit"),
    pytest.param(_user("go on"), False, id="a prompt"),
])
def test_whether_the_operator_ended_the_turn(last, by_hand):
    assert _fold(_user("go"), last).stopped_by_hand is by_hand


def test_words_after_an_interruption_end_the_stop_by_hand():
    answer = {"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn"}}
    assert _fold(_user("[Request interrupted by user]"), _user("go on")).stopped_by_hand is False
    assert _fold(_user("[Request interrupted by user]"), answer).stopped_by_hand is False


@pytest.mark.parametrize("sent_count, words", [
    (3, "途中で切れて、3 回起こしても続きませんでした"),
    (0, "途中で切れて、24 時間たっても起こせませんでした"),
])
def test_the_push_says_in_one_line_how_the_tries_went(sent_count, words):
    assert gave_up_words(LostMark("sid", "u", 1.0, 2.0, sent_count=sent_count)) == words


@pytest.mark.parametrize("row", [
    pytest.param(_user(lost_resume_envelope(MARK)), id="as a prompt"),
    pytest.param({"type": "attachment", "attachment": {
        "type": "queued_command", "commandMode": "prompt", "origin": {"kind": "human"},
        "prompt": lost_resume_envelope(MARK)}}, id="queued while it worked"),
])
def test_the_message_is_not_part_of_what_was_said(row):
    facts = _fold({**_user("go"), "uuid": "u1"}, {**row, "uuid": "c8"})
    assert facts.last_said.uuid == "u1"


def test_the_push_of_a_new_conversation_no_try_of_which_counted_names_the_day():
    assert not_started_words(3) == "新しい会話を 3 回始めようとして、始められませんでした"
    assert not_started_words(0) == "24 時間たっても、新しい会話を始められませんでした"

