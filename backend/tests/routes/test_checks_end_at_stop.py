"""A stop of the backend ends the check commands it waits for, the process as well as the wait, and the ticket channel of
the stream ends quietly. A check left running in a thread holds the exit of the backend until it is over.
"""
from __future__ import annotations

import asyncio
import os
import signal
import sys
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path

import psutil
import pytest

from backend._internal import stop_signal
from backend._internal.stop_signal import BackendStopping
from backend.routes import agent_messages, unified_stream
from backend.tickets import guard_command

WAIT_SEC = 3
POLL_SEC = 0.05
# A check that takes longer than the test, with a process of its own below it: both must be gone after a stop.
SLOW_CHECK = (
    "import os, subprocess, sys, time\n"
    "below = subprocess.Popen(['sleep', '30'])\n"
    "open(sys.argv[1], 'w').write('%d %d' % (os.getpid(), below.pid))\n"
    "time.sleep(30)\n"
)


@pytest.fixture(autouse=True)
def backend_running() -> Iterator[None]:
    stop_signal.accept_work()
    yield
    stop_signal.accept_work()


def _state(pid: int) -> str | None:
    """What `pid` is doing; None once it has ended. A process that was killed keeps its number until the system has
    collected it (a zombie), and that one runs no more."""
    try:
        state = psutil.Process(pid).status()
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return None
    return None if state == psutil.STATUS_ZOMBIE else state


def _is_running(pid: int) -> bool:
    return _state(pid) is not None


async def _until(condition: Callable[[], bool]) -> bool:
    deadline = asyncio.get_running_loop().time() + WAIT_SEC
    while not condition():
        if asyncio.get_running_loop().time() > deadline:
            return False
        await asyncio.sleep(POLL_SEC)
    return True


async def _message_check(command: list[str]) -> None:
    assert (await agent_messages._run_check(command, "text", {}))[0] is None


async def _ticket_check(command: list[str]) -> None:
    with pytest.raises(BackendStopping):
        await guard_command.run_command(command, {})


@pytest.mark.parametrize("run_check", [_message_check, _ticket_check])
def test_a_stop_ends_the_check_and_what_it_started(run_check: Callable[[list[str]], Awaitable[None]],
                                                   tmp_path: Path) -> None:
    pid_path = tmp_path / "pids"

    async def scenario() -> dict[str, str]:
        waiting = asyncio.create_task(run_check([sys.executable, "-c", SLOW_CHECK, str(pid_path)]))
        assert await _until(lambda: pid_path.exists() and len(pid_path.read_text().split()) == 2)
        pids = [int(word) for word in pid_path.read_text().split()]
        names = dict(zip(pids, ("the check", "what it started"), strict=True))
        try:
            stop_signal.end_work()
            await asyncio.wait_for(waiting, WAIT_SEC)
            await _until(lambda: not any(_is_running(pid) for pid in pids))
            return {names[pid]: state for pid in pids if (state := _state(pid)) is not None}
        finally:
            # A red run leaves both running, and the loop would wait for the check's thread at its end.
            for pid in pids:
                if _is_running(pid):
                    os.kill(pid, signal.SIGKILL)

    assert asyncio.run(scenario()) == {}
