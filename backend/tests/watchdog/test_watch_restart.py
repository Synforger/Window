"""A silence that ends within the run that found it: a restart is written as one with its own length, and a backend that
stood still, a restart too long and a freeze after an old restart are all written as no answer."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from backend.tests.watchdog.fake_backends import backend_still_for, nobody_listening
from backend.tests.watchdog.fake_launchctl import FakeLaunchctl
from backend.watchdog import watch_run
from backend.watchdog.life_record import life_file_in, save_start, save_stop
from backend.watchdog.watch_config import WatchConfig
from backend.watchdog.watch_judgement import Transition
from backend.watchdog.watch_run import run_once

LABEL = "com.example.backend"
START = 1_800_000_000.0
OLD_PID, NEW_PID = 100, 200


@pytest.fixture
def launchctl(tmp_path: Path) -> FakeLaunchctl:
    return FakeLaunchctl(tmp_path / "bin")


@pytest.fixture
def state_file(tmp_path: Path) -> Path:
    return tmp_path / "state.json"


@pytest.fixture
def life_file(tmp_path: Path) -> Path:
    path = life_file_in(tmp_path)
    save_start(path, pid=OLD_PID)
    return path


def look(url: str, launchctl: FakeLaunchctl, state_file: Path, life_file: Path, *, timeout_sec: float = 10.0) -> Transition:
    config = WatchConfig(url=url, label=LABEL, state_file=state_file, launchctl=str(launchctl.path),
                         timeout_sec=timeout_sec, life_file=life_file)
    return run_once(config, now=START)


def script_the_looks(monkeypatch, *reasons: str | None, on_return: Callable[[], None] = lambda: None) -> list[str | None]:
    """The looks answer `reasons` one by one, so no test hangs on how fast the machine is. `on_return` runs right before
    the one that answers. The list returned holds what is left."""
    left = list(reasons)

    def why_not_answering(url: str, *, timeout_sec: float) -> str | None:
        reason = left.pop(0)
        if reason is None:
            on_return()
        return reason

    monkeypatch.setattr(watch_run, "why_not_answering", why_not_answering)
    return left


def seconds_in(line: str, pattern: str) -> float:
    return float(re.search(pattern, line).group(1))


def test_a_restart_is_written_as_one_with_the_seconds_from_the_stop_signal(
        monkeypatch, launchctl, state_file, life_file, capsys):
    save_stop(life_file, pid=OLD_PID, now=START - 1.5)
    script_the_looks(monkeypatch, "connection refused", None, on_return=lambda: save_start(life_file, pid=NEW_PID))
    assert look("http://backend", launchctl, state_file, life_file) is Transition.RESTARTED
    [line] = capsys.readouterr().out.splitlines()
    assert "restart: answering again" in line and "no answer" not in line
    assert f"(pid {OLD_PID} -> {NEW_PID})" in line
    assert 1.7 <= seconds_in(line, r"again ([\d.]+)s") < 6
    assert not state_file.exists() and launchctl.calls() == []


def test_a_restart_over_ten_seconds_is_written_as_no_answer(monkeypatch, launchctl, state_file, life_file, capsys):
    save_stop(life_file, pid=OLD_PID, now=START - 9.8)
    script_the_looks(monkeypatch, "connection refused", None, on_return=lambda: save_start(life_file, pid=NEW_PID))
    assert look("http://backend", launchctl, state_file, life_file) is Transition.RECOVERED_IN_RUN
    [line] = capsys.readouterr().out.splitlines()
    assert "no answer for" in line and "(connection refused)" in line and "restart" not in line
    assert seconds_in(line, r"for (\d+)s") >= 10


@pytest.mark.parametrize("reason", ["silent for 10s", "connection refused"])
def test_a_silence_long_after_a_restart_whose_record_is_still_there_is_no_answer(
        monkeypatch, launchctl, state_file, life_file, capsys, reason):
    save_stop(life_file, pid=OLD_PID, now=START - 3600)
    save_start(life_file, pid=NEW_PID)
    script_the_looks(monkeypatch, reason, None)
    assert look("http://backend", launchctl, state_file, life_file) is Transition.RECOVERED_IN_RUN
    [line] = capsys.readouterr().out.splitlines()
    assert "no answer for" in line and f"({reason})" in line and "restart" not in line
    assert seconds_in(line, r"for (\d+)s") < 6


def test_a_backend_heard_again_within_the_run_is_written_with_one_line(launchctl, state_file, life_file, capsys):
    with backend_still_for(4.0) as url:
        assert look(url, launchctl, state_file, life_file, timeout_sec=3.0) is Transition.RECOVERED_IN_RUN
    [line] = capsys.readouterr().out.splitlines()
    assert "(silent for 3s), answering again" in line
    assert 3 <= seconds_in(line, r"for (\d+)s") <= 6
    assert not state_file.exists()


def test_a_backend_that_stays_silent_past_the_run_is_counted_as_before(launchctl, state_file, life_file, capsys):
    save_stop(life_file, pid=OLD_PID, now=START)
    assert look(nobody_listening(), launchctl, state_file, life_file, timeout_sec=0.3) is Transition.STOPPED
    [line] = capsys.readouterr().out.splitlines()
    assert "no answer from" in line and "(connection refused), counting from now" in line
    assert json.loads(state_file.read_text()) == {"stalled_since": START}


def test_only_the_run_that_begins_a_silence_goes_on_looking(monkeypatch, launchctl, state_file, life_file, capsys):
    state_file.write_text(json.dumps({"stalled_since": START - 40}))
    left = script_the_looks(monkeypatch, "connection refused", None)
    assert look("http://backend", launchctl, state_file, life_file) is Transition.NONE
    assert left == [None] and capsys.readouterr().out == ""
