"""Stops the tmux server a test started on a socket of its own. Used by the tests that run a real tmux.

The clean-up does not go through the runner: its commands give up after 2 s without a word, so on a busy machine the
server stayed and the test was green.
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from backend.terminal import runner

#: The limit of one test that runs a real tmux (`pytest.mark.timeout`): that of `pytest.ini` would cut the clean-up off.
REAL_TMUX_TEST_TIMEOUT_SEC = 90
#: How long the server may take to end, all tries together.
STOP_TIMEOUT_SEC = 40.0
#: How long one tmux command may take. A server that is ending by itself waits for its clients, and a client that came
#: meanwhile waits for the server: only giving the client up lets the server end.
TRY_TIMEOUT_SEC = 10.0


def socket_file(socket_name: str) -> Path:
    """Where tmux keeps the socket of `-L <socket_name>`."""
    return Path(os.environ.get("TMUX_TMPDIR") or "/tmp") / f"tmux-{os.getuid()}" / socket_name


def _exit_code(socket_name: str, command: str) -> int | None:
    """The exit code of a tmux command on `socket_name`, None when it did not end in time."""
    try:
        return subprocess.run([runner.TMUX_BIN, "-L", socket_name, command], capture_output=True,
                              timeout=TRY_TIMEOUT_SEC).returncode
    except subprocess.TimeoutExpired:
        return None


def stop_private_tmux(socket_name: str, *, timeout_sec: float = STOP_TIMEOUT_SEC) -> None:
    """End the server on `socket_name`, when there is one, and remove its socket file (`kill-server` leaves it behind).
    Raises when the server could not be ended, so that the test is red instead of leaving it."""
    deadline = time.monotonic() + timeout_sec
    _exit_code(socket_name, "kill-server")
    while _exit_code(socket_name, "list-sessions") in (0, None):
        if time.monotonic() >= deadline:
            raise RuntimeError(f"the test's tmux server still runs: tmux -L {socket_name}")
        time.sleep(0.1)
        _exit_code(socket_name, "kill-server")
    socket_file(socket_name).unlink(missing_ok=True)
