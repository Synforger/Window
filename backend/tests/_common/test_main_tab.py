"""The tab that takes the messages for a fork (`backend/_common/main_tab.py`): the tab it was made from, also after the fork is closed."""
from __future__ import annotations

import asyncio

import pytest

from backend._common import main_tab
from backend._common.main_tab import main_tab_of, note_closing
from backend._common.state import SessionDef
from backend.terminal import tab_closing


@pytest.fixture
def tabs(isolated_state):
    """A main tab, a fork of it, a fork of that fork, a child tab of the main tab and a fork of the child."""
    def put(sid: str, parent: str | None = None, child: bool = False) -> None:
        isolated_state.sessions_meta[sid] = SessionDef(id=sid, agent_id="agent_a", title=sid, created_at=0, parent_id=parent, child=child)

    put("ses_main")
    put("ses_fork", "ses_main")
    put("ses_fork2", "ses_fork")
    put("ses_child", "ses_main", child=True)
    put("ses_child_fork", "ses_child")
    return isolated_state.sessions_meta


def _close(tab_id: str) -> None:
    asyncio.run(tab_closing.close_tab(tab_id, clear_child_memo=False))


@pytest.fixture
def no_terminal(monkeypatch):
    """Closing a tab stops no real terminal."""
    async def stopped(session_id: str) -> bool:
        return True

    monkeypatch.setattr(tab_closing, "stop_tab", stopped)


@pytest.mark.parametrize("asked, main", [
    ("ses_main", "ses_main"), ("ses_fork", "ses_main"), ("ses_fork2", "ses_main"), ("ses_child", "ses_child"),
    ("ses_child_fork", "ses_child"), ("ses_nobody", "ses_nobody"), ("a name", "a name")])
def test_a_fork_leads_to_the_tab_it_was_made_from_and_every_other_tab_to_itself(tabs, asked, main):
    assert main_tab_of(asked) == main


def test_a_closed_fork_still_leads_to_its_main_tab(tabs, no_terminal):
    _close("ses_fork")
    assert "ses_fork" not in tabs and main_tab_of("ses_fork") == "ses_main"
    assert main_tab_of("ses_fork2") == "ses_main"
    _close("ses_fork2")
    assert main_tab_of("ses_fork2") == "ses_main"


def test_a_closed_fork_whose_main_tab_is_closed_too_is_answered_as_it_is(tabs, no_terminal):
    _close("ses_fork2")
    _close("ses_fork")
    _close("ses_main")
    assert main_tab_of("ses_fork2") == "ses_fork2" and main_tab_of("ses_main") == "ses_main"


def test_closing_a_child_or_a_main_tab_writes_nothing_down(tabs, no_terminal):
    _close("ses_child_fork")
    main_tab.CLOSED_FORKS_PATH.unlink()
    _close("ses_child")
    _close("ses_main")
    assert not main_tab.CLOSED_FORKS_PATH.exists()


def test_a_fork_whose_main_tab_was_closed_takes_its_own_messages(tabs, no_terminal):
    _close("ses_main")
    assert main_tab_of("ses_fork") == "ses_fork" and main_tab_of("ses_fork2") == "ses_fork"


def test_the_oldest_closed_forks_are_dropped_and_a_broken_file_is_none(tabs, monkeypatch):
    monkeypatch.setattr(main_tab, "KEPT_FORKS", 1)
    note_closing("ses_fork2")
    note_closing("ses_fork")
    del tabs["ses_fork2"], tabs["ses_fork"]
    assert main_tab_of("ses_fork") == "ses_main" and main_tab_of("ses_fork2") == "ses_fork2"
    main_tab.CLOSED_FORKS_PATH.write_text("[1, 2")
    assert main_tab_of("ses_fork") == "ses_fork"
