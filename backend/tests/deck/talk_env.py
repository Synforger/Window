"""Helpers of the tests of the talks of a row: the rows of a tab's conversation record written by the test, the `Stop` hook of a turn
run through its own handler, and the waits for what the hook and the doors of the sheet leave to the background. Used by `test_talks.py`,
`test_talk_turn.py`, `test_talk_outbox.py` and the tests of the talks between two machines."""
from __future__ import annotations

import itertools
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.deck.doors import notice_sender, talk_delivery, talk_outbox, talk_record, talk_replies
from backend.routes import hooks
from backend.tests.deck.deck_env import deck_env  # noqa: F401

_uuids = itertools.count(1)


def stamp(offset_sec: float = 0.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_sec)).isoformat().replace("+00:00", "Z")


def _row(kind: str, offset_sec: float, **fields) -> dict:
    return {"type": kind, "uuid": f"row-{next(_uuids)}", "timestamp": stamp(offset_sec), **fields}


def user(text: str, *, origin: str = "human", offset_sec: float = 0.0, **fields) -> dict:
    return _row("user", offset_sec, origin={"kind": origin}, message={"role": "user", "content": text}, **fields)


def queued(text: str, *, mode: str = "prompt", origin: str = "human") -> dict:
    return _row("attachment", 0, attachment={"type": "queued_command", "commandMode": mode, "origin": {"kind": origin}, "prompt": text})


def enqueued(text: str) -> dict:
    return _row("queue-operation", 0, operation="enqueue", content=text)


def said(text: str, *, stop: str | None = "end_turn", message_id: str | None = None, offset_sec: float = 0.0) -> dict:
    return _row("assistant", offset_sec, message={"id": message_id or f"msg-{next(_uuids)}", "role": "assistant", "stop_reason": stop,
                                                  "content": [{"type": "text", "text": text}]})


def tool_call() -> dict:
    return _row("assistant", 0, message={"id": f"msg-{next(_uuids)}", "role": "assistant", "stop_reason": "tool_use",
                                         "content": [{"type": "tool_use", "id": "t", "name": "Read", "input": {}}]})


def tool_result() -> dict:
    return _row("user", 0, message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]})


def interrupted() -> dict:
    return _row("user", 0, message={"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]})


def limit_stop() -> dict:
    return _row("assistant", 0, error="rate_limit", isApiErrorMessage=True,
                message={"id": f"msg-{next(_uuids)}", "model": "<synthetic>", "role": "assistant", "stop_reason": "stop_sequence",
                         "content": [{"type": "text", "text": "You've hit your limit"}]})


class Records:
    """The conversation record of each tab, a file the test writes."""

    def __init__(self, root: Path, monkeypatch) -> None:
        self.root = root
        self.paths: dict[str, Path] = {}
        monkeypatch.setattr(talk_record, "jsonl_path_for_session", lambda tab_id: self.paths.get(tab_id))

    def open(self, tab: str, conversation: str = "conversation-1") -> None:
        """The tab's conversation is `conversation` from now on."""
        self.paths[tab] = self.root / "records" / tab / f"{conversation}.jsonl"
        self.paths[tab].parent.mkdir(parents=True, exist_ok=True)
        self.paths[tab].touch()

    def write(self, tab: str, *rows: dict) -> None:
        if tab not in self.paths:
            self.open(tab)
        with self.paths[tab].open("a", encoding="utf-8") as record:
            record.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


@pytest.fixture
def records(deck_env, monkeypatch) -> Records:
    """The records of the tabs, the words of the sheet delivered into `deck_env.typed`, a push that sends nothing and no language check of the answers."""
    monkeypatch.setattr(talk_delivery, "deliver_or_keep", notice_sender.deliver_or_keep)

    async def no_push(*args, **kwargs) -> None:
        return None

    monkeypatch.setattr(hooks, "broadcast_push", no_push)
    # the answers of these tests are English; a test of the language check puts its own in place
    monkeypatch.setattr(hooks, "foreign_prose", lambda text, language: False)
    monkeypatch.setattr(talk_replies, "foreign_prose", lambda text, language: False)
    talk_replies.forget_in_flight()
    talk_outbox.forget_on_way()
    return Records(deck_env.root, monkeypatch)


def settle(env) -> None:
    """Wait for the deliveries the doors of the sheet left in the background."""
    env.client.portal.call(talk_outbox.settled)


def stop(env, tab: str, text: str) -> dict:
    """The `Stop` hook of a turn of `tab` whose last answer is `text`, and what it left to the background done."""
    context = hooks.HookContext(payload={"last_assistant_message": text}, event="Stop", claude_sid="conversation-1", cwd=None, pwa_sid_hdr=tab,
                                transcript=None, bound_path=None, pwa_session_id=tab, title="tab")

    async def run() -> dict:
        answer = await hooks._handle_stop(context)
        await talk_replies.settled()
        return answer

    return env.client.portal.call(run)


def sweep(env) -> None:
    """One look of the patrol over the replies still waited for."""
    async def run() -> None:
        await talk_replies.sweep()
        await talk_replies.settled()

    env.client.portal.call(run)
