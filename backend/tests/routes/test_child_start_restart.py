"""A child tab opened while the backend restarts: the child gets its task once, and there is one child.

`tabs new` asks again with the same request id when the stop of the backend got in the way (`cli/child_open.py`). The
stop is put at each place it can fall on the opening: before the tab is made, right after it is made, while the pane is
waited for and while the launch is being typed. The restart between two requests forgets what a process keeps in memory
and reads the tabs back from their file. Only the pane is faked: the door, the send and the launch are the real ones.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

import backend._common.config as config_mod
import backend.terminal.first_message as fm
import backend.terminal.routes as routes
from backend._common.state import SessionDef
from backend._internal import stop_signal
from backend.routes import child_sessions as cs
from backend.terminal import input_ready

TASK = "<child-start>\ntier=normal\n</child-start>\n\nbuild the parser"
AGENTS = {"agent_a": {"cwd": "/tmp", "display_name": "A", "launcher": True}}


class Pane:
    """What went into the panes: the tab and the first message of each launch typed. `at` maps a place of the opening to
    what happens there once."""

    def __init__(self):
        self.launches: list[tuple[str, str]] = []
        self.at: dict[str, object] = {}

    def reach(self, place: str) -> bool:
        happens = self.at.pop(place, None)
        if happens is not None:
            happens()
        return happens is not None


@pytest.fixture
def pane(monkeypatch, tmp_path, isolated_state):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"uploads_tmp": str(tmp_path / "uploads"), "agents": AGENTS,
                                  "agent_message_check": ["true"]}))
    monkeypatch.setattr(config_mod, "CONFIG_PATH", config)
    config_mod.get_config.cache_clear()
    monkeypatch.setattr(input_ready, "LAUNCH_MARKS_PATH", tmp_path / "launch_marks.json")
    isolated_state.sessions_meta["ses_p"] = SessionDef(id="ses_p", agent_id="agent_a", title="lead", created_at=1)
    isolated_state.save_sessions_meta()
    faked = Pane()

    async def judge(*_a, **_k):
        faked.reach("checking")

    async def make_pane(_sid, **_):
        faked.reach("opened")

    async def nothing(*_a, **_k):
        return None

    async def typeable(_sid, _timeout):
        if faked.reach("waiting for the pane"):
            await asyncio.sleep(30)     # the stop ends the wait
        return True

    def keys(sid, text=None, key=None, enter=False):
        if text and "--first-message-file " in text:
            faked.reach("typing")
            faked.launches.append((sid, Path(text.split("--first-message-file ", 1)[1]).read_text(encoding="utf-8")))
        return True

    monkeypatch.setattr(cs, "judge", judge)
    monkeypatch.setattr(cs, "ensure_pty_session_for", make_pane)
    monkeypatch.setattr(cs, "jsonl_path_for_session", lambda _sid: None)
    monkeypatch.setattr(routes, "hold_while_waking", nothing)
    monkeypatch.setattr(fm, "uses_launcher", lambda _sid: True)
    monkeypatch.setattr(fm, "claude_in_pane", lambda _sid: False)
    monkeypatch.setattr(fm, "move_before_reopening", nothing)
    monkeypatch.setattr(fm, "ensure_pty_session_for", nothing)
    monkeypatch.setattr(fm, "wait_until_typeable", typeable)
    monkeypatch.setattr(fm, "tmux_send_keys", keys)
    monkeypatch.setattr(fm, "register_claude_when_ready", nothing)
    monkeypatch.setattr(fm, "first_message_command", lambda _sid, path: f"launch --first-message-file {path}")
    stop_signal.accept_work()
    _forget_memory()
    yield faked
    stop_signal.accept_work()
    _forget_memory()


def _forget_memory() -> None:
    for table in (input_ready._events, input_ready._launch_started, input_ready._marks, input_ready._typed,
                  fm._held, fm._typers, cs._kept_for_launch):
        table.clear()


def _restart(state) -> None:
    """The backend is another process now: nothing in memory, the tabs and the launch marks read from their files."""
    _forget_memory()
    stored = state._load_sessions_meta()
    state.sessions_meta.clear()
    state.sessions_meta.update(stored)
    input_ready.restore_launch_marks()
    stop_signal.accept_work()


def _ask(request_id: str = "req-1", text: str = TASK):
    app = FastAPI()
    app.include_router(cs.router)
    with TestClient(app) as client:
        return client.post("/sessions/ses_p/children", data={"text": text, "title": "parser", "request_id": request_id})


def _children(state) -> list[SessionDef]:
    return [m for m in state.sessions_meta.values() if m.child]


def _assert_one_child_with_the_task_once(state, pane) -> None:
    [child] = _children(state)
    [(typed_to, message)] = pane.launches
    assert typed_to == child.id and message.count("build the parser") == 1
    assert child.task_owed is False


def test_a_stop_before_the_tab_is_made_makes_none_and_the_next_request_opens_it(pane, isolated_state):
    pane.at["checking"] = stop_signal.end_work
    refused = _ask()
    assert refused.status_code == 503 and refused.json()["detail"]["code"] == "child_session_backend_stopping"
    assert _children(isolated_state) == [] and pane.launches == []
    _restart(isolated_state)
    assert _ask().json()["started"] is True
    _assert_one_child_with_the_task_once(isolated_state, pane)


@pytest.mark.parametrize("place", ["opened", "waiting for the pane"])
def test_a_stop_after_the_tab_is_made_leaves_it_owed_and_the_next_request_hands_the_task_to_it(
        pane, isolated_state, place):
    pane.at[place] = stop_signal.end_work
    first = _ask().json()
    assert first["started"] is False and first["stopping"] is True and first["task_owed"] is True
    assert pane.launches == []
    _restart(isolated_state)
    assert isolated_state.sessions_meta[first["id"]].task_owed is True
    again = _ask().json()
    assert again["id"] == first["id"] and again["started"] is True
    _assert_one_child_with_the_task_once(isolated_state, pane)


def test_a_stop_while_the_launch_is_typed_and_a_lost_answer_type_it_once(pane, isolated_state):
    pane.at["typing"] = stop_signal.end_work
    first = _ask().json()
    assert first["started"] is True
    _restart(isolated_state)
    again = _ask().json()           # the answer never reached the parent, which asks again
    assert again["id"] == first["id"] and again["started"] is True
    _assert_one_child_with_the_task_once(isolated_state, pane)


def test_the_same_request_opens_one_child_and_another_request_another(pane, isolated_state):
    first, again = _ask().json(), _ask().json()
    assert first["id"] == again["id"]
    _assert_one_child_with_the_task_once(isolated_state, pane)
    assert _ask("req-2").json()["id"] != first["id"]
    assert len(_children(isolated_state)) == 2 and len(pane.launches) == 2


def test_a_repeated_request_is_checked_like_the_first(pane, isolated_state, monkeypatch):
    pane.at["opened"] = stop_signal.end_work
    _ask()
    _restart(isolated_state)
    checked: list[str] = []

    async def judge(_session, text, _receiver):
        checked.append(text)

    monkeypatch.setattr(cs, "judge", judge)
    _ask(text=TASK + " and more")
    assert checked == [TASK + " and more"]


def test_a_task_kept_in_memory_for_a_starting_claude_is_kept_again_only_after_a_restart(pane, isolated_state,
                                                                                       monkeypatch):
    """An agent without `launcher`: its claude is started with the terminal, and the task waits in memory for it."""
    monkeypatch.setattr(fm, "uses_launcher", lambda _sid: False)

    async def terminal_with_a_starting_claude(sid, **_):
        input_ready.mark_starting(sid)
        input_ready.note_launch_typed(sid, "claude")

    monkeypatch.setattr(cs, "ensure_pty_session_for", terminal_with_a_starting_claude)
    first = _ask().json()
    assert first["started"] is True and first["task_owed"] is True
    assert _ask().json()["task_owed"] is True
    assert len(fm._held[first["id"]]) == 1
    _restart(isolated_state)
    assert fm._held == {}
    again = _ask().json()
    assert again["id"] == first["id"] and len(fm._held[first["id"]]) == 1
