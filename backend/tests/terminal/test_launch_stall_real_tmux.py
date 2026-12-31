"""Launches that do not start, made in a real tmux pane: each leaves its own `why=` in the line of the give up, and no
word of the pane's screen goes to the log. The tmux server is this file's own, one for all of its tests (a server that
ends with each test and a client that starts the next one can wait for each other), the shell is `zsh -f`, and the claude is `cat` under the name `claude`: it draws the file it is given and
waits."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest

from backend.terminal import input_ready, launch_give_up, pty_discover, receipt, runner
from backend.tests.terminal.private_tmux import REAL_TMUX_TEST_TIMEOUT_SEC, stop_private_tmux

pytestmark = [pytest.mark.skipif(shutil.which("tmux") is None or shutil.which("zsh") is None,
                                 reason="tmux or zsh is not installed"),
              pytest.mark.timeout(REAL_TMUX_TEST_TIMEOUT_SEC)]

# How long the pane may take to get to a state. The gate the tests are run through starts them at the lowest priority:
# the first tmux server then took 15 s at a load of 89 (0.03 s at the normal priority), so four times that.
PANE_TIMEOUT_SEC = 60.0
PANE_LOOK_SEC = 0.05
TALK = "the-words-of-a-conversation-7391"
RULE = "─" * 60
TRUST_WINDOW = f"""{RULE}
 Quick safety check: is this a project you created or one you trust?

 ❯ 1. Yes, I trust this folder
   2. No, exit

 Enter to confirm · Esc to cancel
"""
LOGIN_WINDOW = """ Select login method:

 ❯ 1. Claude account with subscription
   2. Anthropic Console account
"""
INPUT_SCREEN = f"""⏺ {TALK}
  zsh: command not found: {TALK}
  Resume from summary ({TALK})
{RULE}
❯\x20
{RULE}
  ? for shortcuts
"""


@dataclass(frozen=True)
class Tab:
    """A tab whose pane is a shell in a folder of the test's own, with a `claude` to run in it."""

    session_id: str
    folder: Path

    def claude_drawing(self, screen: str) -> str:
        """The command of a claude that draws `screen` and waits."""
        (self.folder / "screen").write_text(screen, encoding="utf-8")
        return f"{self.folder / 'claude'} {self.folder / 'screen'} -"

    def launch(self, command: str) -> None:
        """Type `command` the way a launch is typed."""
        input_ready.mark_starting(self.session_id)
        assert runner.tmux_send_keys(self.session_id, text=command, enter=True)
        input_ready.note_launch_typed(self.session_id, command)

    def wait_for_text(self, words: str, times: int = 1) -> None:
        _until(lambda: receipt.pane_text(self.session_id).count(words) >= times, words)

    def wait_for_claude(self) -> None:
        _until(lambda: pty_discover.claude_in_pane(self.session_id), "a claude in the pane")


def _until(is_there, what: str) -> None:
    deadline = time.monotonic() + PANE_TIMEOUT_SEC
    while not is_there():
        assert time.monotonic() < deadline, f"the pane did not get to: {what}"
        time.sleep(PANE_LOOK_SEC)


@pytest.fixture(scope="module")
def tmux_server():
    """A tmux server on a socket of this file's own, which stays up between the tests."""
    socket_name = f"cpc-stall-test-{os.getpid()}"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runner, "TMUX_SOCKET_NAME", socket_name)
        keeper = runner._run_tmux("new-session", "-d", "-s", "keeper", "zsh", "-f", timeout=PANE_TIMEOUT_SEC)
        assert keeper is not None and keeper.returncode == 0
        yield
        stop_private_tmux(socket_name)


@pytest.fixture
def tab(tmux_server, tmp_path):
    made = Tab(f"ses_stall_{uuid.uuid4().hex[:8]}", tmp_path)
    (tmp_path / "claude").symlink_to(shutil.which("cat"))
    name = runner._tmux_session_name(made.session_id)
    started = runner._run_tmux("new-session", "-d", "-s", name, "-x", "120", "-y", "40", "-c", str(tmp_path),
                               "zsh", "-f", timeout=PANE_TIMEOUT_SEC)
    assert started is not None and started.returncode == 0
    made.wait_for_text("% ")
    yield made
    runner._run_tmux("kill-session", "-t", name, timeout=PANE_TIMEOUT_SEC)
    input_ready.forget(made.session_id)


def _give_up(tab: Tab, monkeypatch, caplog) -> str:
    """Let the wait for the launch give up now, and answer the line it wrote."""
    monkeypatch.setattr(input_ready, "LAUNCH_GIVE_UP_SEC", 0.0)

    async def scenario():
        assert await input_ready.wait_launched(tab.session_id) is False
        await launch_give_up.written()

    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        asyncio.run(scenario())
    (line,) = [record.getMessage() for record in caplog.records
               if record.getMessage().startswith("gave up waiting for claude:")]
    return line


@pytest.mark.parametrize("screen, words, why", [(TRUST_WINDOW, "Yes, I trust", "window-trust"),
                                                (LOGIN_WINDOW, "Select login", "window-login")],
                         ids=["trust", "login"])
def test_a_launch_stopped_at_a_window_of_claude_names_the_window(tab, monkeypatch, caplog, screen, words, why):
    tab.launch(tab.claude_drawing(screen))
    tab.wait_for_text(words)
    tab.wait_for_claude()
    assert f"claude=yes why={why} " in _give_up(tab, monkeypatch, caplog)


def test_a_command_the_shell_does_not_find_leaves_its_exit_status(tab, monkeypatch, caplog):
    tab.launch("no-such-launch-command")
    tab.wait_for_text("command not found")
    tab.wait_for_text("% ", times=2)
    assert "claude=no why=command-exited exit=127 " in _give_up(tab, monkeypatch, caplog)


def test_a_command_that_fails_by_itself_is_an_exit_of_unknown_status(tab, monkeypatch, caplog):
    tab.launch(f"{tab.folder / 'claude'} {tab.folder / 'no-such-file'}")
    tab.wait_for_text("% ", times=2)
    assert "claude=no why=command-exited exit=unknown " in _give_up(tab, monkeypatch, caplog)


def test_a_claude_that_waits_without_a_screen_is_told_apart(tab, monkeypatch, caplog):
    tab.launch(str(tab.folder / "claude"))
    tab.wait_for_claude()
    line = _give_up(tab, monkeypatch, caplog)
    assert "claude=yes why=unknown-screen " in line
    assert line.endswith(" window=none")


def test_a_claude_whose_input_is_drawn_and_that_never_announced_itself_is_no_hook(tab, monkeypatch, caplog):
    tab.launch(tab.claude_drawing(INPUT_SCREEN))
    tab.wait_for_text("? for shortcuts")
    tab.wait_for_claude()
    line = _give_up(tab, monkeypatch, caplog)
    assert "claude=yes why=no-hook " in line
    assert TALK not in caplog.text


def test_no_word_of_the_screen_is_written_when_the_shell_is_back(tab, monkeypatch, caplog):
    tab.launch(f"echo {TALK}; {TALK}")
    tab.wait_for_text("% ", times=2)
    tab.wait_for_text("command not found")
    assert "why=command-exited exit=127 " in _give_up(tab, monkeypatch, caplog)
    assert TALK not in caplog.text


def test_a_command_that_still_runs_without_a_claude_is_told_apart(tab, monkeypatch, caplog):
    tab.launch("sleep 60")
    _until(lambda: launch_give_up._look(tab.session_id).shell_in_front is False, "sleep in front")
    line = _give_up(tab, monkeypatch, caplog)
    assert "claude=no why=command-running " in line
    assert " front=sleep " in line


def test_a_launch_that_was_never_typed_says_so(tab, monkeypatch, caplog):
    input_ready.mark_starting(tab.session_id)
    assert "typed=nothing pane=yes claude=no why=not-typed " in _give_up(tab, monkeypatch, caplog)


def test_a_tab_with_no_terminal_says_so(tab, monkeypatch, caplog):
    input_ready.mark_starting(tab.session_id)
    runner._run_tmux("kill-session", "-t", runner._tmux_session_name(tab.session_id), timeout=PANE_TIMEOUT_SEC)
    assert "pane=no claude=no why=no-terminal " in _give_up(tab, monkeypatch, caplog)


def test_a_tmux_that_does_not_answer_is_not_read_as_no_terminal(tab, monkeypatch, caplog):
    input_ready.mark_starting(tab.session_id)
    monkeypatch.setattr(runner, "_run_tmux", lambda *_args, **_options: None)
    assert "pane=unknown claude=unknown why=unknown " in _give_up(tab, monkeypatch, caplog)
