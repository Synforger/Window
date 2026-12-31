"""The clean-up of a test's own tmux server: nothing stays, however slow tmux answers, and a server that stays is said."""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from backend.terminal import runner
from backend.tests.terminal.private_tmux import REAL_TMUX_TEST_TIMEOUT_SEC, socket_file, stop_private_tmux

pytestmark = [pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux is not installed"),
              pytest.mark.timeout(REAL_TMUX_TEST_TIMEOUT_SEC)]


@pytest.fixture
def server(request):
    """A tmux server on a socket of this test's own."""
    name = f"cpc-private-{os.getpid()}"
    request.addfinalizer(lambda: stop_private_tmux(name))
    tmux = shutil.which("tmux")
    started = subprocess.run([tmux, "-L", name, "-f", "/dev/null", "new-session", "-d", "/bin/sh"],
                             capture_output=True, timeout=30)
    assert started.returncode == 0, started.stderr
    return name


def _tmux_that(tmp_path: Path, line: str) -> str:
    """A tmux command that runs `line` before it hands its arguments to the real one."""
    fake = tmp_path / "tmux"
    fake.write_text(f"#!/bin/sh\n{line}\nexec {shutil.which('tmux')} \"$@\"\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    return str(fake)


def test_a_tmux_slower_than_the_runners_own_limit_leaves_no_server_and_no_file(server, tmp_path, monkeypatch):
    slow = f"[ \"$3\" = kill-server ] && sleep {runner.TMUX_CMD_TIMEOUT_SEC + 0.5}"
    monkeypatch.setattr(runner, "TMUX_BIN", _tmux_that(tmp_path, slow))
    assert socket_file(server).exists()
    stop_private_tmux(server)
    assert not socket_file(server).exists()


def test_a_server_that_does_not_end_is_said(server, tmp_path, monkeypatch):
    with monkeypatch.context() as patched:  # the server is ended by the real tmux after the test
        patched.setattr(runner, "TMUX_BIN", _tmux_that(tmp_path, "[ \"$3\" = kill-server ] && exit 0"))
        with pytest.raises(RuntimeError, match=server):
            stop_private_tmux(server, timeout_sec=1)
    assert socket_file(server).exists()


def test_a_command_that_hangs_is_given_up_and_the_server_ended_by_the_next(server, tmp_path, monkeypatch):
    monkeypatch.setattr("backend.tests.terminal.private_tmux.TRY_TIMEOUT_SEC", 0.5)
    once = f"[ \"$3\" = kill-server ] && mkdir {tmp_path}/hung 2>/dev/null && exec sleep 30"
    monkeypatch.setattr(runner, "TMUX_BIN", _tmux_that(tmp_path, once))
    stop_private_tmux(server)
    assert not socket_file(server).exists()


def test_no_server_is_nothing_to_stop():
    stop_private_tmux(f"cpc-private-none-{os.getpid()}")
