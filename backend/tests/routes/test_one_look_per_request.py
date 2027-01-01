"""One request for the children of a tab, or for what the machine holds, looks once at the panes and the processes.

Only tmux is stood in for (`runner._run_tmux`): the shell of every tab's pane is this process, and a real process named
`claude` runs under it. The reads of the process table are counted on the real ones.
"""
from __future__ import annotations

import os
import subprocess

import psutil
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

import backend.routes.capacity as capacity_routes
import backend.routes.child_sessions as child_sessions
import backend.terminal.runner as runner
from backend._common.state import SessionDef, SleepMark
from backend.capacity import capacity_sensors
from backend.capacity.capacity_sensors import MemoryNow
from backend.sleep import sleep_sensors
from backend.sleep.sleep_judgement import CLAUDE_NOT_RUNNING, CLAUDE_UNKNOWN
from backend.terminal.pane_look import PaneLook

TABS = ("ses_p", "ses_c", "ses_d")


class Machine:
    """What was asked of tmux and of the process table. `is_listing_silent`: tmux does not answer the listing of all
    panes, and answers the rest."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, ...]] = []
        self.table_reads = 0
        self.children_asks = 0             # each `Process.children()` reads the whole table for one process
        self.is_listing_silent = False

    def tmux(self, *args: str, timeout: float = 2.0, text: bool = False) -> subprocess.CompletedProcess | None:
        self.asked.append(args)
        if "-a" in args and self.is_listing_silent:
            return None
        out = ""
        if args[0] == "list-panes":
            out = "".join(f"pwa-{tab}\t{os.getpid()}\n" for tab in TABS) if "-a" in args else f"{os.getpid()}\n"
        return subprocess.CompletedProcess(args, 0, stdout=out if text else out.encode(), stderr="")


@pytest.fixture
def claude(tmp_path):
    process = subprocess.Popen(["claude", "60"], executable="/bin/sleep", cwd=tmp_path)
    yield process
    process.kill()
    process.wait(timeout=5)


@pytest.fixture
def machine(monkeypatch, isolated_state, claude) -> Machine:
    """A parent tab with two child tabs, each with a claude in its pane."""
    fake = Machine()
    monkeypatch.setattr(runner, "USE_TMUX_WRAP", True)
    monkeypatch.setattr(runner, "_run_tmux", fake.tmux)
    for tab in TABS:
        isolated_state.sessions_meta[tab] = SessionDef(id=tab, agent_id="agent_a", title=tab, created_at=0,
                                                       parent_id=None if tab == "ses_p" else "ses_p",
                                                       child=tab != "ses_p")
    whole_table, own_children = psutil.pids, psutil.Process.children

    def pids() -> list[int]:
        fake.table_reads += 1
        return whole_table()

    def children(process: psutil.Process, recursive: bool = False) -> list[psutil.Process]:
        fake.children_asks += 1
        return own_children(process, recursive)

    monkeypatch.setattr(psutil, "pids", pids)
    monkeypatch.setattr(psutil.Process, "children", children)
    return fake


def _get(router: APIRouter, path: str) -> dict:
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        response = client.get(path)
    assert response.status_code == 200
    return response.json()


def test_the_children_of_a_tab_are_read_from_one_look(machine):
    answer = _get(child_sessions.router, "/sessions/ses_p/children")
    assert [child["id"] for child in answer["children"]] == ["ses_c", "ses_d"]
    for child in answer["children"]:
        assert not {CLAUDE_NOT_RUNNING, CLAUDE_UNKNOWN} & set(child["blocked_by"])
    assert [args[:2] for args in machine.asked] == [("list-panes", "-a")]
    assert machine.table_reads == 1 and machine.children_asks == 0


def test_sleeping_children_are_answered_without_a_look(machine, isolated_state):
    for tab in ("ses_c", "ses_d"):
        isolated_state.sessions_meta[tab].sleep = SleepMark(claude_sid="s", record="/r/s.jsonl", slept_at=1)
    answer = _get(child_sessions.router, "/sessions/ses_p/children")
    assert [child["blocked_by"] for child in answer["children"]] == [None, None]
    assert machine.asked == [] and machine.table_reads == 0 and machine.children_asks == 0


def test_the_capacity_is_read_from_one_look(machine, monkeypatch):
    monkeypatch.setattr(capacity_sensors, "read_memory_now", lambda: MemoryNow(
        total_mb=32768.0, available_mb=5000.0, level=1, swap_used_mb=0.0))
    monkeypatch.setattr(capacity_sensors, "read_usage", lambda: {})
    monkeypatch.setattr(capacity_routes.compact_first, "recent", lambda: [])    # not this machine's file
    answer = _get(capacity_routes.router, "/capacity")
    assert answer["tabs"]["with_claude"] == len(TABS)
    assert [args[:2] for args in machine.asked] == [("list-panes", "-a")]
    assert machine.table_reads == 1 and machine.children_asks == 0


def test_when_tmux_does_not_answer_the_look_each_tab_is_asked_by_itself(machine):
    machine.is_listing_silent = True
    assert [tab.has_claude for tab in capacity_sensors.read_tabs()] == [True] * len(TABS)
    assert sum("-t" in args for args in machine.asked) == len(TABS)


def test_a_process_that_ended_after_the_look_is_not_under_the_claude(machine, tmp_path):
    ended = subprocess.Popen(["/bin/sleep", "60"], cwd=tmp_path)
    try:
        pane_look = PaneLook.take()
    finally:
        ended.kill()
        ended.wait(timeout=5)
    tree = sleep_sensors.process_tree(os.getpid(), pane_look=pane_look)
    assert tree == sleep_sensors.process_tree(os.getpid())
    assert all("?" not in node.names for node in tree)
