"""A configuration that lists tabs of a fake `home` machine, and the board started afresh for each test."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace

import pytest

import backend._common.config as config_mod
from backend.peer_tabs import board, peer_board, peer_stream, row_store
from backend.tests.async_run import run
from backend.tests.peer_tabs.fake_peer import FakePeer

#: An address of the tailnet: a request from it is the operator's screen, one from `testclient` a program here.
SCREEN = ("100.64.0.5", 50000)
#: The tier tab of `tiers/A` and the oldest tab of `normal` on the other machine, and a child of the first.
TIER_TAB = "ses_aaaaaaaaaaaa"
NORMAL_TAB = "ses_bbbbbbbbbbbb"
CHILD_TAB = "ses_cccccccccccc"


def peer_row(tab: str, **fields: object) -> dict:
    """A row of the other machine's tab list."""
    return {"id": tab, "agent_id": "agent_home", "title": tab, "created_at": 1, "parent_id": None, "child": False,
            "tier_tab": None, "tier": None, "account_id": "home_account", "sleep": None, "list_in_other": True,
            "pin": 0, "pin_folder": "x", **fields}


def peer_rows() -> list[dict]:
    return [peer_row(TIER_TAB, tier_tab="tiers/A", tier="tiers/A"),
            peer_row(NORMAL_TAB, tier="normal"),
            peer_row(CHILD_TAB, tier="tiers/A", child=True, parent_id=TIER_TAB)]


async def until(condition: Callable[[], object], timeout_sec: float = 3.0) -> None:
    """Wait on the loop until `condition` holds."""
    deadline = time.monotonic() + timeout_sec
    while not condition():
        assert time.monotonic() < deadline, "the condition never held"
        await asyncio.sleep(0.01)


def learn() -> None:
    """One screen connects long enough for the lists to be read, and leaves."""
    async def look() -> None:
        board.screen_opened()
        await until(board.list_rows)
        board.screen_closed()
    run(look())


def peer_threads() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name in ("peer-stream", "peer-call")]


@pytest.fixture
def home():
    peer = FakePeer()
    peer.sessions = peer_rows()
    yield peer
    peer.close()


@pytest.fixture
def peer_config(tmp_path, monkeypatch, home):
    """Write the configuration: `write()` again after changing `settings`."""
    path = tmp_path / "peer-config.json"
    settings = {
        "agents": {"agent_a": {"cwd": str(tmp_path), "display_name": "Agent A"}},
        "accounts": {"personal": {"env": {}}},
        "deck_books_dir": "/nonexistent/deck-books",
        "agent_message_peers": {"home": {
            "url": home.url, "address": "100.64.0.9",
            "show_tabs": {"agent": "agent_home", "as_agent": "agent_a", "tiers": ["normal", "tiers/A"]}}},
    }

    def write() -> None:
        path.write_text(json.dumps(settings))
        config_mod.get_config.cache_clear()

    monkeypatch.setattr(config_mod, "CONFIG_PATH", path)
    write()
    return SimpleNamespace(settings=settings, write=write)


@pytest.fixture
def peers(isolated_state, monkeypatch, peer_config, home, tmp_path):
    """The `home` machine as this backend sees it, with nothing read from it yet."""
    monkeypatch.setattr(row_store, "PEER_TABS_PATH", tmp_path / "peer_tabs.json")
    monkeypatch.setattr(peer_stream, "RETRY_MIN_SEC", 0.02)
    monkeypatch.setattr(peer_stream, "RETRY_MAX_SEC", 0.05)
    monkeypatch.setattr(peer_board, "LIST_EVERY_SEC", 30.0)
    board.__init__()
    yield SimpleNamespace(home=home, config=peer_config, state=isolated_state)
    board.close()
    board.__init__()
