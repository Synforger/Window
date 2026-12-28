"""What the record of a tab says about words that were given to it: whether they entered the conversation (a user's row or a queued one, not a
row that only queues them), the last answer of the turn that read them, and whether that turn was broken off or another one started after it."""
from __future__ import annotations

import time

from backend.deck.doors.talk_turn import read_turn
from backend.jsonl.jsonl_predicates import AGENT_MESSAGE_OPENING, agent_envelope
from backend.tests.deck.talk_env import enqueued, interrupted, limit_stop, queued, said, tool_call, tool_result, user

WORDS = "what is this about"
NOTICE = "Sent by the client (the operator did not type this):\n<limit-resume account=\"a\">carry on</limit-resume>"


def _read(*rows, via: str = "sheet", since: float = 0.0, used: frozenset[str] = frozenset()):
    return read_turn(list(rows), needle=WORDS, via=via, since=since, used=used)


def test_words_enter_by_a_users_row_or_a_queued_one_and_not_by_the_row_that_queues_them() -> None:
    assert _read(said("earlier")) is None
    assert _read(enqueued(WORDS)) is None
    assert _read(user(f"[voice]   {WORDS}\n"), said("an answer")).reply == "an answer"
    assert _read(user("other"), tool_call(), queued(WORDS), tool_result(), said("read midway")).reply == "read midway"


def test_the_last_answer_of_the_turn_is_the_reply_and_the_turn_is_ended_by_its_last_row() -> None:
    running = _read(user(WORDS), said("let me look", stop="tool_use"), tool_call())
    assert (running.reply, running.is_ended, running.is_followed, running.is_broken) == ("let me look", False, False, False)
    done = _read(user(WORDS), said("looking", stop="tool_use"), tool_call(), tool_result(), said("found it"))
    assert (done.reply, done.is_ended, done.is_followed) == ("found it", True, False)


def test_a_turn_that_starts_after_the_words_turn_ended_is_told_and_the_reply_stays_the_words_turns() -> None:
    turn = _read(user(WORDS), said("the answer"), user("next thing"), said("about the next thing"))
    assert (turn.reply, turn.is_followed) == ("the answer", True)
    notified = _read(user(WORDS), said("the answer"), user("<task-notification>done</task-notification>", origin="task-notification"), said("noted"))
    assert (notified.reply, notified.is_followed) == ("the answer", True)


def test_a_message_or_a_notice_of_the_background_that_cuts_in_while_the_turn_runs_does_not_end_it() -> None:
    message = agent_envelope(AGENT_MESSAGE_OPENING, "other", "ses_x", "by the way")
    turn = _read(user(WORDS), tool_call(), tool_result(), queued("by the way"), queued("<task-notification/>", mode="task-notification", origin="task-notification"),
                 user(message), said("both read"))
    assert (turn.reply, turn.is_followed, turn.is_broken) == ("both read", False, False)


def test_a_turn_broken_off_by_an_interrupt_is_told() -> None:
    assert _read(user(WORDS), said("working", stop="tool_use"), interrupted()).is_broken
    assert _read(user(WORDS), interrupted(), user("something else"), said("other")).is_broken


def test_a_turn_stopped_by_a_limit_goes_on_in_the_turn_that_carries_it_on() -> None:
    stopped = _read(user(WORDS), said("half", stop="tool_use"), limit_stop())
    assert (stopped.reply, stopped.is_followed, stopped.is_broken) == ("half", False, False)
    for carry_on in (user(NOTICE), user("continue"), user("Your limit has reset.", origin="auto-continuation", isMeta=True)):
        turn = _read(user(WORDS), limit_stop(), carry_on, said("carried on"))
        assert (turn.reply, turn.is_followed, turn.is_ended) == ("carried on", False, True)
    cancelled = {"type": "system", "subtype": "informational", "content": "Usage limit continue cancelled"}
    assert _read(user(WORDS), limit_stop(), cancelled).is_broken


def test_words_of_the_chat_are_the_newest_row_the_operator_typed_that_no_talk_has_taken_and_that_nothing_queued_after() -> None:
    old = user(WORDS, offset_sec=-3600)
    assert _read(old, said("old"), via="chat", since=time.time() - 60) is None
    carried = user(agent_envelope(AGENT_MESSAGE_OPENING, "other", "ses_x", WORDS))
    assert _read(carried, said("a tab's words"), via="chat") is None
    first = user(WORDS)
    assert _read(first, said("first"), via="chat", used=frozenset({first["uuid"]})) is None
    assert _read(first, said("first"), enqueued(WORDS), via="chat") is None
    assert _read(first, said("first"), user(WORDS), said("second"), via="chat").reply == "second"


def test_a_row_that_only_thinks_does_not_end_the_turn() -> None:
    thinking = {"type": "assistant", "message": {"id": "m", "role": "assistant", "stop_reason": None, "content": [{"type": "thinking", "thinking": ""}]}}
    turn = _read(user(WORDS), thinking, user("cut in while thinking"), said("both read"))
    assert (turn.reply, turn.is_followed) == ("both read", False)
