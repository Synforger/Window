"""What is read of a tab to answer whether it goes on by itself (`tab_work/work_sensors.py`)."""
from __future__ import annotations

import os
import subprocess
import time
from types import SimpleNamespace

import pytest

from backend.sleep import sleep_judgement as j
from backend.sleep import sleep_sensors as sensors
from backend.tab_work import WorkReading, WorkState, read_work, work_sensors
from backend.terminal.pty_discover import ClaudeLook


@pytest.fixture
def _tabs(monkeypatch):
    tabs = {"ses_open": SimpleNamespace(sleep=None), "ses_asleep": SimpleNamespace(sleep=object())}
    monkeypatch.setattr(work_sensors, "sessions_meta", tabs)
    monkeypatch.setattr(work_sensors._config, "MACHINE_NAME", "home")


def _no_read(*_args, **_kwargs):
    raise AssertionError("this tab has nothing to read")


@pytest.mark.parametrize(("tab_id", "state"), [
    ("other:ses_open", WorkState.UNKNOWN), ("other:ses_gone", WorkState.UNKNOWN), ("ses_gone", WorkState.IDLE),
    ("home:ses_gone", WorkState.IDLE), ("ses_asleep", WorkState.IDLE)])
def test_a_tab_with_no_claude_here_is_answered_without_a_read(monkeypatch, _tabs, tab_id, state):
    monkeypatch.setattr(work_sensors, "gather", _no_read)
    assert read_work(tab_id, 20) == WorkReading(state)


def test_a_command_three_hours_old_no_longer_shows_its_tab_at_work(monkeypatch, tmp_path, _tabs):
    record = tmp_path / "c.jsonl"
    record.write_text('{"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}]}}\n')
    os.utime(record, (time.time() - 14400, time.time() - 14400))
    monkeypatch.setattr(sensors, "look_for_claude", lambda _sid, **_options: ClaudeLook(os.getpid()))
    monkeypatch.setattr(sensors, "claude_started_at", lambda _pid: 0.0)
    monkeypatch.setattr(sensors.input_ready, "is_ready", lambda _sid: True)
    monkeypatch.setattr(sensors.jsonl_watcher, "get_jsonl_for", lambda _sid: record)
    child = subprocess.Popen(["/bin/sh", "-c", "sleep 30 && true"])
    try:
        deadline = time.time() + 5
        while time.time() < deadline and "sleep" not in j.foreign_processes(sensors.process_tree(os.getpid())):
            time.sleep(0.05)
        assert read_work("ses_open", 20).state is WorkState.WORKING
        later = time.time() + 3 * 3600
        monkeypatch.setattr(work_sensors, "time", SimpleNamespace(time=lambda: later))
        assert read_work("ses_open", 20).state is WorkState.IDLE
    finally:
        child.kill()
        child.wait()


def test_a_tab_started_again_over_a_tool_call_is_not_at_work(monkeypatch, tmp_path, _tabs):
    record = tmp_path / "c.jsonl"
    record.write_text('{"type": "assistant", "timestamp": "2026-01-01T00:00:00Z",'
                      ' "message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash"}]}}\n')
    monkeypatch.setattr(sensors, "look_for_claude", lambda _sid, **_options: ClaudeLook(os.getpid()))
    monkeypatch.setattr(sensors.input_ready, "is_ready", lambda _sid: True)
    monkeypatch.setattr(sensors.jsonl_watcher, "get_jsonl_for", lambda _sid: record)
    monkeypatch.setattr(sensors, "process_tree", lambda _pid, **_options: ())
    monkeypatch.setattr(sensors, "claude_started_at", lambda _pid: time.time() - 3600)
    assert read_work("ses_open", 20).state is WorkState.IDLE
    monkeypatch.setattr(sensors, "claude_started_at", lambda _pid: 0.0)
    assert read_work("ses_open", 20).state is WorkState.WORKING
