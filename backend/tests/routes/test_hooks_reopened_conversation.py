"""Which conversation a tab is reopened on after its claude was given another one (`routes/hooks.py`, the SessionStart
hook, read through `session_resolver.resume_command_for`). A move to another account, and a fork, name the conversation
their claude opens; `/clear` and `/resume` in that claude leave it."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.jsonl.jsonl_watcher as jsonl_watcher
import backend.routes.hooks as hooks_router
from backend._common.state import register_session
from backend.terminal.session_resolver import resume_command_for

MOVED_SID = "7a1c9e2e-1111-2222-3333-444455556666"
LATER_SID = "7a1c9e2e-7777-8888-9999-000011112222"


class Tab:
    """A tab whose claude was started on `MOVED_SID`, as a move to another account leaves it."""

    def __init__(self, folder):
        self._folder = folder
        self.meta = register_session("agent_a", title="T", resume_session_id=MOVED_SID)
        app = FastAPI()
        app.include_router(hooks_router.router)
        self._client = TestClient(app)

    def opens(self, claude_sid: str, source: str, *, has_record: bool = True) -> None:
        """The hook of the tab's claude, which opened the conversation `claude_sid`."""
        record = self._folder / f"{claude_sid}.jsonl"
        if has_record:
            record.write_text("{}\n")
        answer = self._client.post("/hooks/event", headers={"X-PWA-SID": self.meta.id}, json={
            "hook_event_name": "SessionStart", "session_id": claude_sid, "transcript_path": str(record),
            "source": source})
        assert answer.status_code == 200


@pytest.fixture
def tab(monkeypatch, isolated_state, tmp_path):
    monkeypatch.setattr(jsonl_watcher, "_PERSIST_PATH", tmp_path / "bindings.json")
    monkeypatch.setattr(jsonl_watcher, "_bindings", {})
    monkeypatch.setattr(jsonl_watcher, "_confirmed_paths", {})

    async def refresh(_sid):
        return None

    monkeypatch.setattr(hooks_router.pty_discover, "refresh_tier", refresh)
    return Tab(tmp_path)


@pytest.mark.parametrize("source", ["clear", "resume"])
def test_a_moved_tab_is_reopened_on_the_conversation_its_claude_went_on_to(tab, source):
    tab.opens(MOVED_SID, "resume")
    tab.opens(LATER_SID, source)
    assert resume_command_for(tab.meta.id).endswith(f"--resume {LATER_SID}")


def test_a_moved_tab_cleared_and_not_talked_to_since_does_not_get_the_cleared_conversation_back(tab):
    tab.opens(MOVED_SID, "resume")
    tab.opens(LATER_SID, "clear", has_record=False)       # claude writes the record at the first message
    assert resume_command_for(tab.meta.id) is None


@pytest.mark.parametrize("source", ["resume", "compact"])
def test_a_moved_tab_whose_claude_stays_on_the_conversation_is_reopened_on_it(tab, source):
    tab.opens(MOVED_SID, source, has_record=False)        # named by the move alone: the record is not there to be read
    assert resume_command_for(tab.meta.id).endswith(f"--resume {MOVED_SID}")
