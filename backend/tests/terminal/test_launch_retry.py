"""The launch typed into a new pane when tmux gives no answer (`runner._send_launch_alias`), the watch on a reopening
(`runner._autoresume_watchdog`) and the stop of a tab's terminal (`tab_stop.stop_claude`). tmux is replaced at the one
call every command of it goes through."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import backend.jsonl.jsonl_watcher as jsonl_watcher
import backend.terminal.input_ready as input_ready
import backend.terminal.pty_discover as pty_discover
import backend.terminal.runner as runner
import backend.terminal.tab_stop as tab_stop
from backend.terminal.pty_discover import ClaudeLook
from backend.tests.async_run import run

SID = "ses_launch_retry"
COMMAND = "agent_a --resume claude-a"


@pytest.fixture
def tmux(monkeypatch):
    """A tmux that gives no answer to `has-session` the first `silent` times it is asked, and says the session is there
    while `exists`. `keys` collects the `send-keys` it got, which get no answer while `send_is_silent`. The tab is one
    whose launch is about to be typed."""
    seen = SimpleNamespace(silent=0, exists=True, send_is_silent=False, keys=[])

    def run_tmux(*args, **_kwargs):
        if args[0] == "has-session":
            if seen.silent:
                seen.silent -= 1
                return None
            return SimpleNamespace(returncode=0 if seen.exists else 1)
        if args[0] == "send-keys":
            seen.keys.append(args)
            return None if seen.send_is_silent else SimpleNamespace(returncode=0)
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(runner, "_run_tmux", run_tmux)
    monkeypatch.setattr(runner, "LAUNCH_RETRY_LOOK_SEC", 0.001, raising=False)
    monkeypatch.setattr(tab_stop, "GONE_LOOK_SEC", 0.001, raising=False)
    monkeypatch.setattr(tab_stop, "look_for_claude", lambda _sid: ClaudeLook(None))
    input_ready.mark_starting(SID)
    yield seen
    input_ready.forget(SID)
    runner.pty_sessions.pop(SID, None)


def _launch() -> None:
    run(runner._send_launch_alias(SID, COMMAND, fallback_delay=0))


def _terminal() -> SimpleNamespace:
    return SimpleNamespace(control_mode=False, exit_event=asyncio.Event())


# --- the typing ---

def test_a_launch_that_typed_nothing_is_typed_again_until_it_goes_in(tmux):
    tmux.silent = 3
    _launch()
    assert len(tmux.keys) == 1 and SID in input_ready._marks


def test_a_launch_that_may_have_gone_in_is_not_typed_again_and_is_waited_for(tmux):
    tmux.send_is_silent = True
    _launch()
    assert len(tmux.keys) == 1
    assert SID in input_ready._marks and input_ready.launching(SID)


def test_a_launch_that_never_goes_in_is_given_up_and_whoever_waits_is_told_so(tmux, monkeypatch):
    tmux.silent = 10 ** 9
    monkeypatch.setattr(runner, "LAUNCH_RETRY_SEC", 0.05, raising=False)

    async def scenario():
        waiter = asyncio.create_task(input_ready.wait_launched(SID))
        await runner._send_launch_alias(SID, COMMAND, fallback_delay=0)
        return await asyncio.wait_for(waiter, 5)

    assert run(scenario()) is False
    assert tmux.keys == [] and input_ready.is_ready(SID) and not input_ready.launching(SID)


def test_nothing_is_typed_into_a_terminal_that_replaced_the_one_of_the_launch(tmux, monkeypatch):
    """A restart or a move during the wait makes another terminal, which types its own launch."""
    own, other = _terminal(), _terminal()
    runner.pty_sessions[SID] = own

    async def replaced_meanwhile(*_args, **_kwargs):
        runner.pty_sessions[SID] = other

    monkeypatch.setattr(runner, "wait_for_prompt", replaced_meanwhile)
    run(runner._send_launch_alias(SID, COMMAND, session=own))
    assert tmux.keys == [] and input_ready.launching(SID)          # the flag is the new launch's


# --- the watch on a reopening ---

@pytest.mark.parametrize("went_in, typed", [(True, 1), (False, 0)], ids=["typed", "given up"])
def test_the_watch_starts_once_the_launch_is_typed_and_ends_with_one_given_up(tmux, monkeypatch, went_in, typed):
    monkeypatch.setattr(pty_discover, "tmux_pane_pids", lambda _sid: [])
    monkeypatch.setattr(jsonl_watcher, "list_bindings", lambda: {})

    async def scenario():
        launch = asyncio.get_running_loop().create_future()
        watch = asyncio.create_task(runner._autoresume_watchdog(
            SID, "agent_a", initial_delay=0, max_wait=0.01, interval=0.005, launch=launch))
        await asyncio.sleep(0.1)
        assert tmux.keys == []                                     # the clock has not started
        launch.set_result(went_in)
        await watch

    run(scenario())
    assert len(tmux.keys) == typed


# --- the stop ---

@pytest.mark.parametrize("silent, exists, stopped", [
    (0, False, True),
    (2, False, True),           # seen to be gone at a later look
    (0, True, False),           # still there
    (10 ** 9, True, False),     # tmux never answers: the session may still be there
], ids=["gone", "seen late", "still there", "no answer"])
def test_a_stop_is_done_only_once_the_terminal_is_seen_to_be_gone(tmux, monkeypatch, silent, exists, stopped):
    tmux.silent, tmux.exists = silent, exists
    monkeypatch.setattr(tab_stop, "GONE_WAIT_SEC", 0.05, raising=False)
    assert tab_stop.stop_claude(SID) is stopped
