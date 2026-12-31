"""The name of what a launch stopped at, from one look at the pane (the looks of a real pane are in
`test_launch_stall_real_tmux`)."""
from __future__ import annotations

import pytest

from backend.terminal import launch_stall
from backend.terminal.launch_stall import PaneLook, read_stall

RULE = "─" * 40


def _claude(screen: str) -> PaneLook:
    return PaneLook(has_terminal=True, runs_claude=True, shell_in_front=False, screen=screen)


def _shell(screen: str) -> PaneLook:
    return PaneLook(has_terminal=True, runs_claude=False, shell_in_front=True, screen=screen)


@pytest.mark.parametrize("screen, window", [
    ("Quick safety check: is this a project you trust?\n❯ 1. Yes, I trust this folder\n  2. No, exit", "trust"),
    (" Select login method:\n ❯ 1. Claude account with subscription", "login"),
    (" ❯ 1. Resume from summary (instant, recommended)\n   2. Resume full session as-is", "resume-choice"),
    (" WARNING: Claude Code running in Bypass Permissions mode\n ❯ 1. No, exit\n   2. Yes, I accept", "bypass-accept"),
    (" Choose the text style that looks best with your terminal\n ❯ 1. Dark mode", "theme"),
    (" Detected a custom API key in your environment\n ❯ 1. No", "api-key"),
    (" New MCP server found in this project: x\n ❯ 1. Use this", "mcp"),
    # a narrow pane breaks a phrase into lines, inside the dialog's side borders
    ("│ Yes, I trust   │\n│ this folder    │", "trust"),
])
def test_each_known_window_is_named(screen, window):
    stall = read_stall(_claude(screen), "resume")
    assert (stall.why, stall.window) == (f"window-{window}", window)
    assert launch_stall.words_for_sender(stall.why)


def test_a_window_whose_words_are_not_known_is_still_a_window():
    assert read_stall(_claude(" Something new?\n ❯ 1. Yes\n   2. No"), "new").why == launch_stall.WINDOW_OTHER


def test_the_words_of_a_window_quoted_in_a_conversation_are_no_window():
    screen = f"⏺ Yes, I trust this folder\n{RULE}\n❯ \n{RULE}\n  ? for shortcuts"
    assert read_stall(_claude(screen), "resume").why == launch_stall.NO_HOOK


@pytest.mark.parametrize("error, status", [("zsh: command not found: main", "127"),
                                           ("zsh: no such file or directory: ./main", "127"),
                                           ("zsh: permission denied: ./main", "126"),
                                           ("main: something went wrong", "unknown"),
                                           ("  zsh: command not found: quoted", "unknown")])
def test_the_exit_status_is_the_one_the_shell_s_own_words_tell(error, status):
    stall = read_stall(_shell(f"% main\n{error}\n% "), "new")
    assert (stall.why, stall.exit_status) == (launch_stall.COMMAND_EXITED, status)


def test_an_old_error_above_the_last_lines_is_not_this_launch_s():
    screen = "zsh: command not found: old\n" + "output\n" * 8 + "% "
    assert read_stall(_shell(screen), "new").exit_status == "unknown"


def test_a_window_left_on_the_screen_of_a_shell_that_is_back_is_kept_as_a_clue():
    stall = read_stall(_shell(" ❯ 1. Yes, I trust this folder\n% "), "new")
    assert (stall.why, stall.window) == (launch_stall.COMMAND_EXITED, "trust")


def test_a_shell_that_could_not_be_looked_at_is_unknown():
    stall = read_stall(PaneLook(has_terminal=True, runs_claude=False), "new")
    assert (stall.why, stall.line_count) == (launch_stall.UNKNOWN, None)
    assert launch_stall.words_for_sender(stall.why) is None


def test_a_claude_whose_screen_was_not_read_is_unknown_and_not_an_unknown_screen():
    assert read_stall(PaneLook(has_terminal=True, runs_claude=True), "new").why == launch_stall.UNKNOWN
