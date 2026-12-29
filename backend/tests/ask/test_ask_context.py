"""An ask says how full the conversation is after its answer (`backend/ask/ask_turn.py`, `turn_limit.py`): the tokens
its last answer read, from the record, against the window size the `Stop` hook gave. The record is a real file the
made-up tab writes to as Claude Code would."""
from __future__ import annotations

import asyncio
import json
import time

import pytest

from backend.ask import ask_turn, limit_watch, screen_watch, turn_waiters
from backend.tests.ask.conftest import NO_CONTEXT, TAB
from backend.tests.async_run import run
from backend.tests.limit_samples import iso, message_row, tool_call

USAGE = {"input_tokens": 12, "cache_read_input_tokens": 40000, "cache_creation_input_tokens": 5666, "output_tokens": 900}


@pytest.fixture
def record(head, tmp_path, monkeypatch):
    """The tab's record, with an earlier answer in it; the wait for the answer's row is made short."""
    path = tmp_path / "head.jsonl"
    head.record = path
    head.answers = False
    _write(path, _answer_row("old", {"input_tokens": 900000}, iso(time.time() - 3600)))
    monkeypatch.setattr(limit_watch, "SHORT_POLL_SEC", 0.01)
    monkeypatch.setattr(limit_watch, "ANSWER_ROW_WAIT_SEC", 0.2)
    return path


def _write(path, *rows) -> None:
    """Add the rows; one with no time of its own is written now."""
    with path.open("a", encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps(row | {"timestamp": row["timestamp"] or iso(time.time())}) + "\n")


def _answer_row(uuid: str, usage: dict | None, timestamp: str | None = None) -> dict:
    row = message_row(uuid, None, "assistant", [{"type": "text", "text": "quiet"}], timestamp)
    row["message"].update({"stop_reason": "end_turn"} | ({"usage": usage} if usage is not None else {}))
    return row


def _tool_row(uuid: str, usage: dict) -> dict:
    row = tool_call(uuid, None, None)
    row["message"].update({"stop_reason": "tool_use", "usage": usage})
    return row


def _end_turn(window: int | None) -> None:
    asyncio.get_running_loop().call_soon(turn_waiters.turn_ended, TAB, "quiet", "claude-uuid", window)


def _context(head, window: int | None, *rows) -> dict:
    """The context the ask answers when its turn writes `rows` and then ends."""
    def turn() -> None:
        _write(head.record, *rows)
        _end_turn(window)
    head.after_typing = turn
    answer = run(ask_turn.ask(TAB, "Describe the tavern."))
    assert answer["answer"] == "quiet"
    return answer["context"]


def test_the_tokens_the_answer_read_stand_against_the_window_of_the_hook(head, record):
    assert _context(head, 200000, _answer_row("a", USAGE)) == {"tokens": 45678, "window": 200000, "pct": 22.8}


def test_what_is_not_known_is_none_and_the_answer_still_comes(head, record):
    assert _context(head, None, _answer_row("a", USAGE)) == {"tokens": 45678, "window": None, "pct": None}
    assert _context(head, 200000) == {"tokens": None, "window": 200000, "pct": None}     # not the earlier turn's 900000
    assert _context(head, 200000, _answer_row("b", None))["tokens"] is None


def test_a_row_no_model_answered_is_not_an_empty_context(head, record):
    zeros = {"input_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    assert _context(head, 200000, _answer_row("error", zeros))["tokens"] is None


def test_the_row_of_a_tool_call_is_waited_past_for_the_answers(head, record):
    def turn() -> None:
        _write(record, _tool_row("t", {"input_tokens": 100}))
        _end_turn(200000)
        asyncio.get_running_loop().call_later(0.05, _write, record, _answer_row("a", USAGE))
    head.after_typing = turn
    assert run(ask_turn.ask(TAB, "Look at the picture."))["context"]["tokens"] == 45678


def test_a_tool_calls_count_is_not_given_when_the_answers_row_never_comes(head, record):
    assert _context(head, 200000, _tool_row("t", {"input_tokens": 100}))["tokens"] is None


def test_the_stream_ends_with_the_same_context(head, record, monkeypatch):
    monkeypatch.setattr(screen_watch, "read_screen", lambda session_id: None)

    def turn() -> None:
        _write(record, _answer_row("a", USAGE))
        _end_turn(1000000)
    head.after_typing = turn

    async def scenario() -> list[dict]:
        return [event async for event in (await ask_turn.ask_stream(TAB, "Describe the tavern.")).events]
    assert run(scenario())[-1] == {"type": "final", "text": "quiet", "session": "claude-uuid",
                                   "context": {"tokens": 45678, "window": 1000000, "pct": 4.6}}


def test_a_tab_with_no_record_answers_with_nothing_known(head):
    assert run(ask_turn.ask(TAB, "hello"))["context"] == NO_CONTEXT
