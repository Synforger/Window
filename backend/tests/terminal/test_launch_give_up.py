"""Every wait for a claude that gives up leaves one line in the log: which wait, what was typed, what the pane held."""
from __future__ import annotations

import asyncio
import logging

import pytest

from backend.terminal import input_ready, launch_give_up, pty_discover

SID = "ses_give_up"
COMMAND = "main --resume 7a1c9e2e-1111-2222-3333-444455556666"


@pytest.fixture(autouse=True)
def pane(monkeypatch):
    """A tab with a pane that holds a shell and no claude."""
    monkeypatch.setattr(pty_discover, "scan_panes",
                        lambda ids: {sid: pty_discover.PaneState(has_session=True, runs_claude=False) for sid in ids})
    input_ready.forget(SID)
    yield
    input_ready.forget(SID)


def _lines(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records
            if record.getMessage().startswith("gave up waiting for claude:")]


def _run(caplog, wait) -> list[str]:
    async def scenario():
        await wait()
        await launch_give_up.written()

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())
    return _lines(caplog)


@pytest.mark.parametrize("command, typed", [(COMMAND, "resume"), ("main --model opus", "new"), (None, "nothing")])
def test_a_launch_given_up_says_what_was_typed_and_that_no_claude_ran(monkeypatch, caplog, command, typed):
    monkeypatch.setattr(input_ready, "LAUNCH_GIVE_UP_SEC", 0.02)
    monkeypatch.setattr(input_ready, "LAUNCH_LOOK_SEC", 0.001)

    async def wait():
        input_ready.mark_starting(SID)
        if command is not None:
            input_ready.note_launch_typed(SID, command)
        assert await input_ready.wait_launched(SID) is False

    (line,) = _run(caplog, wait)
    assert line == (f"gave up waiting for claude: session={SID} wait=launch waited=0s typed={typed} pane=yes claude=no"
                    f" why=unknown front=none since_launch=0s lines=none window=none")
    assert "7a1c9e2e" not in line


def test_the_wait_before_typing_leaves_its_line(monkeypatch, caplog):
    monkeypatch.setattr(input_ready, "INPUT_READY_TIMEOUT_SEC", 0.01)

    async def wait():
        input_ready.mark_starting(SID)
        assert await input_ready.wait_ready(SID) is False

    (line,) = _run(caplog, wait)
    assert f"session={SID} wait=keys " in line


def test_the_look_for_the_process_of_a_launch_leaves_its_line(monkeypatch, caplog):
    monkeypatch.setattr(pty_discover, "_claude_info_in_pane", lambda _sid: None)

    async def wait():
        input_ready.mark_starting(SID)
        input_ready.note_launch_typed(SID, COMMAND)
        await pty_discover.register_claude_when_ready(SID, max_wait=0.02, interval=0.001)

    (line,) = _run(caplog, wait)
    assert f"session={SID} wait=process " in line and "typed=resume" in line


def test_a_look_at_a_pane_nothing_was_typed_into_leaves_no_line(monkeypatch, caplog):
    monkeypatch.setattr(pty_discover, "_claude_info_in_pane", lambda _sid: None)

    async def wait():
        input_ready.mark_ready(SID)
        await pty_discover.register_claude_when_ready(SID, max_wait=0.02, interval=0.001)

    assert _run(caplog, wait) == []


def test_a_claude_that_announced_itself_leaves_no_line(caplog):
    async def wait():
        input_ready.mark_starting(SID)
        input_ready.mark_ready(SID)
        assert await input_ready.wait_launched(SID) is True
        assert await input_ready.wait_ready(SID) is True

    assert _run(caplog, wait) == []


def test_a_pane_that_cannot_be_looked_at_is_written_as_unknown(monkeypatch, caplog):
    def broken(_ids):
        raise OSError("no process table")

    monkeypatch.setattr(pty_discover, "scan_panes", broken)

    async def wait():
        input_ready.note_give_up(SID, wait="wake", waited_sec=105)

    (line,) = _run(caplog, wait)
    assert line == (f"gave up waiting for claude: session={SID} wait=wake waited=105s typed=nothing pane=unknown claude=unknown"
                    " why=unknown front=none since_launch=none lines=none window=none")
