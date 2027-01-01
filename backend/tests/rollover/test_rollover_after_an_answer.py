"""Tests of the watch when the operator talks to a tab it asked to close: the tab is asked again as soon as the turn
that answered is over, at most once in `REASK_AFTER_SECS`, and not when that turn was cut off. Also what counts as an
answer (`operator_waiting.is_answered`). The record is a file in tmp; typing, tmux and claude are replaced."""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

import pytest

import backend.rollover.rollover as watch
from backend._common.state import SessionDef
from backend.jsonl.jsonl_predicates import AGENT_MESSAGE_OPENING
from backend.rollover import ahead_notice, held_notice
from backend.rollover.operator_waiting import OperatorWaiting, is_answered

LINE = {"working": {"context_pct": 50}}
RELAYED = f'{AGENT_MESSAGE_OPENING}\n<agent-message from="tools" session="ses_b">\nhello\n</agent-message>'


def _said(text: str) -> dict:
    return {"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": text}}


def _queued(text: str) -> dict:
    return {"type": "attachment", "attachment": {
        "type": "queued_command", "commandMode": "prompt", "origin": {"kind": "human"}, "prompt": text}}


def _wrote(text: str, stop: str = "end_turn", **extra) -> dict:
    content = [{"type": "text", "text": text}] if text else [{"type": "thinking", "thinking": "hm"}]
    return {"type": "assistant", **extra, "message": {"model": "claude-opus", "stop_reason": stop, "content": content}}


INTERRUPT = _said("[Request interrupted by user]")
API_ERROR = _wrote("API Error: 529", "stop_sequence", isApiErrorMessage=True)


class Tabs:
    def __init__(self, monkeypatch, folder: Path, state) -> None:
        self.folder, self.state = folder, state
        self.records: dict[str, Path] = {}
        self.busy: set[str] = set()
        self.on_the_way: set[str] = set()
        self.pct: dict[str, int] = {}
        self.sent: list[tuple[str, str]] = []
        for name in ("_refused", "_talked", "_held_from", "_hurried_at", "_seen", "_pending", "_asked_at", "_lapse_logged",
                     "_queued_logged", "_held", "_started"):
            monkeypatch.setattr(watch, name, type(getattr(watch, name))(), raising=True)
        monkeypatch.setattr(watch, "settings_for", lambda sid: LINE)
        monkeypatch.setattr(watch.jsonl_watcher, "get_jsonl_for", self.records.get)
        monkeypatch.setattr(watch, "is_busy", lambda sid: sid in self.busy)
        monkeypatch.setattr(watch, "context_pct_of", lambda sid: self.pct[sid])
        monkeypatch.setattr(watch, "claude_in_pane", lambda sid: True)
        monkeypatch.setattr(watch, "background_shells", lambda sid, record: watch.BackgroundShells(shells=[]))
        monkeypatch.setattr(watch, "operator_waiting",
                            lambda sid, conversation: OperatorWaiting([], int(sid in self.on_the_way), True))
        for notice in (held_notice, ahead_notice):
            monkeypatch.setattr(notice, "claude_in_pane", lambda sid: False, raising=False)

        async def typed(sid, payload, idempotency_key=None, **_):
            self.sent.append((sid, payload["text"]))
            return {"ok": True}

        monkeypatch.setattr(watch, "pty_send", typed)

    def add(self, sid: str, pct: int = 57, quiet_minutes: float = 0) -> None:
        self.state.sessions_meta[sid] = SessionDef(id=sid, agent_id="agent_a", title=sid, created_at=0)
        self.records[sid], self.pct[sid] = self.folder / f"{sid}.jsonl", pct
        self.write(sid, _said("build it"), _wrote("built"), quiet_minutes=quiet_minutes)

    def write(self, sid: str, *rows: dict, quiet_minutes: float = 0) -> None:
        with self.records[sid].open("a", encoding="utf-8") as fh:
            fh.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        at = time.time() - quiet_minutes * 60
        os.utime(self.records[sid], (at, at))

    def tick(self) -> str | None:
        return asyncio.run(watch.tick())

    def ask(self, sid: str) -> None:
        """Let the watch ask the tab, and the ask reach its record."""
        assert self.tick() == sid
        self.write(sid, _queued(self.sent[-1][1]))

    def later(self, sid: str, seconds: float) -> None:
        key = str(self.records[sid])
        for times in (watch._asked_at, watch._hurried_at, watch._held_from):
            if key in times:
                times[key] -= seconds


@pytest.fixture
def tabs(monkeypatch, tmp_path, isolated_state) -> Tabs:
    return Tabs(monkeypatch, tmp_path, isolated_state)


def test_a_tab_that_answered_the_operator_is_asked_again_without_the_gap(tabs, caplog):
    tabs.add("ses_a")
    tabs.ask("ses_a")
    tabs.busy.add("ses_a")
    tabs.write("ses_a", _said("what is left?"))
    assert tabs.tick() is None                        # it is answering
    tabs.busy.clear()
    tabs.write("ses_a", _wrote("two things are left"))
    with caplog.at_level("INFO"):
        assert tabs.tick() == "ses_a"
    assert "after_answer=1" in caplog.text


def test_it_goes_before_a_tab_that_has_been_quiet_longer(tabs):
    tabs.add("ses_a")
    tabs.ask("ses_a")
    tabs.add("ses_b", quiet_minutes=20)
    tabs.write("ses_a", _said("what is left?"), _wrote("two things"))
    assert tabs.tick() == "ses_a"


def test_the_ask_after_an_answer_comes_once_in_the_gap(tabs):
    tabs.add("ses_a")
    tabs.ask("ses_a")
    tabs.write("ses_a", _said("what is left?"), _wrote("two things"))
    tabs.ask("ses_a")
    tabs.write("ses_a", _said("do not close yet"), _wrote("I will not"))
    assert tabs.tick() is None
    tabs.later("ses_a", watch.REASK_AFTER_SECS + 1)
    tabs.ask("ses_a")
    tabs.write("ses_a", _said("and the other one?"), _wrote("that is done"))
    assert tabs.tick() is None                        # the last one came after an answer too, just now


def test_an_ask_typed_while_it_answered_does_not_use_up_the_one_after_the_answer(tabs):
    tabs.add("ses_a")
    tabs.ask("ses_a")
    tabs.busy.add("ses_a")
    tabs.write("ses_a", _said("look into this"), _wrote("looking", "tool_use"))
    assert tabs.tick() is None
    tabs.later("ses_a", watch.REASK_AFTER_SECS + 1)
    tabs.ask("ses_a")
    tabs.busy.clear()
    tabs.write("ses_a", _wrote("here is what I found"))
    assert tabs.tick() == "ses_a"


@pytest.mark.parametrize("rows", [
    [_said("stop"), _wrote("well", "tool_use"), INTERRUPT],
    [_said("go on")],
    [_said("go on"), _wrote("", "end_turn")],
    [_said("go on"), _wrote("first", "tool_use"), API_ERROR],
], ids=["interrupted", "taken_back", "no_text", "api_error"])
def test_a_turn_that_did_not_answer_waits_for_the_gap(tabs, rows):
    tabs.add("ses_a")
    tabs.ask("ses_a")
    tabs.write("ses_a", *rows)
    assert tabs.tick() is None
    tabs.later("ses_a", watch.REASK_AFTER_SECS + 1)
    assert tabs.tick() == "ses_a"


def test_words_still_on_their_way_wait(tabs):
    tabs.add("ses_a")
    tabs.ask("ses_a")
    tabs.write("ses_a", _said("what is left?"), _wrote("two things"))
    tabs.on_the_way.add("ses_a")
    assert tabs.tick() is None


def test_under_the_line_nothing_is_asked(tabs):
    tabs.add("ses_a")
    tabs.ask("ses_a")
    tabs.pct["ses_a"] = 20
    tabs.write("ses_a", _said("what is left?"), _wrote("two things"))
    assert tabs.tick() is None


def test_a_message_of_another_tab_is_not_the_operator_talking(tabs):
    tabs.add("ses_a")
    tabs.ask("ses_a")
    tabs.later("ses_a", watch.REASK_AFTER_SECS + 1)
    tabs.write("ses_a", _queued(tabs.sent[-1][1]), _said(RELAYED), _wrote("read"))
    watch._asked_at[str(tabs.records["ses_a"])] = time.time()
    assert tabs.tick() is None


def test_the_memory_goes_with_the_record(tabs):
    tabs.add("ses_a")
    tabs.ask("ses_a")
    tabs.write("ses_a", _said("what is left?"), _wrote("two things"))
    tabs.ask("ses_a")
    tabs.write("ses_a", _said("and this?"))
    tabs.tick()
    assert watch._hurried_at and watch._talked
    tabs.records["ses_a"] = tabs.folder / "next.jsonl"
    tabs.pct["ses_a"] = 5
    tabs.write("ses_a", _said("hello"))
    tabs.tick()
    assert not watch._hurried_at and not watch._talked


@pytest.mark.parametrize("rows, expected", [
    ([_said("a?"), _wrote("b")], True),
    ([_said("a?"), _wrote("b", "tool_use"), _wrote("", "end_turn")], True),
    ([_said("a?"), _wrote("b"), _said(RELAYED), _wrote("read")], True),          # another turn after the answer
    ([_said("a?"), API_ERROR, _wrote("b")], True),                                # it was tried again
    ([_wrote("b"), _said("a?")], False),
    ([_said("a?"), _wrote("b", "tool_use")], False),
    ([_said("a?"), _wrote("b"), INTERRUPT], False),
    ([_said("a?"), _wrote("b", isSidechain=True)], False),
    ([], False),
])
def test_what_counts_as_an_answer(rows, expected):
    assert is_answered(rows[::-1]) is expected
