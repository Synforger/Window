"""A move to another account that stops the claude of a tab set up for asks ends the ask that waits on it, at once, so
that the program can ask again (`accounts/account_move.py`, `ask/turn_waiters.py`).

The made-up tab of the ask tests, and the move of `conftest.py` with its stop and start recorded.
"""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException

from backend._common.state import SessionDef, SleepMark, StreamState, stream_states
from backend.accounts import account_move
from backend.ask import ask_turn, turn_waiters
from backend.fork.lineage import LineageCut
from backend.jsonl import routes as jsonl_routes
from backend.routes import overview
from backend.terminal.pty_discover import ClaudeLook
from backend.tests.accounts.conftest import CLAUDE_ID, write_record
from backend.tests.ask.conftest import TAB, head  # noqa: F401 (= a fixture)
from backend.tests.async_run import run
from backend.tests.fork.test_fork import SAMPLE

CUT = (409, "ask_not_ready", "account_move")


@pytest.fixture
def asked(shared, head, monkeypatch, isolated_state):
    """The tab the asks go to is the tab the move moves; a claude runs in it."""
    meta = SessionDef(id=TAB, agent_id=shared.tab.agent_id, title="Head", created_at=0, account_id="personal")
    isolated_state.sessions_meta[TAB] = meta
    write_record(shared.folder / f"{CLAUDE_ID}.jsonl", SAMPLE)
    monkeypatch.setattr(turn_waiters, "_stopping", False)
    monkeypatch.setattr(account_move, "takes_asks", lambda _sid: True)
    monkeypatch.setattr(account_move, "look_for_claude", lambda _sid: ClaudeLook(4242))
    head.meta = meta
    return head


def refusal(error: HTTPException) -> tuple[int, str, str]:
    return error.status_code, error.detail["code"], error.detail["params"]["reason"]


async def move() -> None:
    await account_move.move_tab_account(TAB, "work")


def ask_cut_by(asked, during_the_typing: bool = False) -> tuple[int, str, str]:
    """Ask, move the tab while the ask waits, and → how the ask was refused."""

    async def play():
        asked.answers = False
        if during_the_typing:
            async def typing(*_args, **_options):
                await move()
                await asyncio.Event().wait()
            ask_turn.deliver_message, before = typing, ask_turn.deliver_message
        asking = asyncio.create_task(ask_turn.ask(TAB, "hello", timeout_sec=600))
        try:
            if not during_the_typing:
                while not asked.typed:
                    await asyncio.sleep(0.001)
                await move()
            with pytest.raises(HTTPException) as caught:
                await asyncio.wait_for(asking, 5)
        finally:
            if during_the_typing:
                ask_turn.deliver_message = before
        return refusal(caught.value)

    return run(play())


@pytest.mark.parametrize("during_the_typing", [False, True])
def test_a_move_ends_the_ask_at_once_and_the_next_ask_is_taken(asked, during_the_typing):
    assert ask_cut_by(asked, during_the_typing) == CUT
    assert turn_waiters._waiters == {}
    assert asked.keys == []                                   # no Escape is pressed into the claude of the other account
    asked.answers = True
    assert run(ask_turn.ask(TAB, "hello again"))["answer"] == "the answer"


def test_the_stream_of_a_cut_ask_ends_with_the_refusal(asked):
    async def play():
        asked.answers = False
        stream = await ask_turn.ask_stream(TAB, "hello", timeout_sec=600)
        await move()
        return [event async for event in stream.events]

    last = run(asyncio.wait_for(play(), 5))[-1]
    assert (last["type"], last["code"], last["params"]["reason"]) == ("error", "ask_not_ready", "account_move")


def turn_under_way() -> list[str]:
    """A question, the call of a tool and its result, as Claude Code writes them before the answer."""
    rows = [("user", {"role": "user", "content": "hello"}),
            ("assistant", {"role": "assistant", "id": "msg_1", "stop_reason": "tool_use",
                           "content": [{"type": "tool_use", "id": "call_1", "name": "Bash", "input": {}}]}),
            ("user", {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": "x"}]})]
    return [json.dumps({"type": kind, "uuid": f"row-{number}", "parentUuid": f"row-{number - 1}" if number else None,
                        "sessionId": CLAUDE_ID, "timestamp": f"2026-01-01T00:00:0{number}.000Z", "message": message})
            for number, (kind, message) in enumerate(rows)]


@pytest.mark.parametrize("cut", [LineageCut.CLEAN_TURN, LineageCut.THROUGH_TOOL_RESULTS])
def test_the_cut_turn_does_not_keep_the_tab_working(asked, shared, cut):
    """The conversation the move wrote ends in a turn nothing goes on with: taken up by the watcher of the records, as the
    first read of it does, it raises no mark, so that the next ask is not refused as busy."""
    write_record(shared.record, turn_under_way())
    stream_states[TAB] = StreamState()
    stream_states[TAB].busy = True

    async def play():
        await account_move.move_tab_account(TAB, "work", cut=cut)
        written = shared.folder / f"{asked.meta.resume_session_id}.jsonl"
        await jsonl_routes._initialize_sid_tail(TAB, jsonl_routes.SessionTailState(), written)
        jsonl_routes._process_new_lines(TAB, [(line, 0) for line in written.read_text().splitlines()])

    try:
        run(play())
        assert overview.busy_reason(TAB) is None
    finally:
        stream_states.pop(TAB, None)


def test_the_wake_of_a_sleeping_tab_does_not_end_the_ask_that_waits_for_it(asked):
    asked.meta.sleep = SleepMark(claude_sid=CLAUDE_ID, record="/nowhere", slept_at=1, account_id="personal")

    async def play():
        waiter = turn_waiters.start_waiting(TAB)
        await move()
        return waiter.stopped.is_set()

    assert run(play()) is False


def test_a_claude_that_did_not_stop_leaves_the_ask_waiting(asked, monkeypatch):
    async def not_stopped(_sid):
        return False

    monkeypatch.setattr(account_move, "stop_tab_claude", not_stopped)

    async def play():
        waiter = turn_waiters.start_waiting(TAB)
        with pytest.raises(HTTPException):
            await move()
        return waiter.stopped.is_set()

    assert run(play()) is False
