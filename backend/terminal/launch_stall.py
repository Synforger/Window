"""Names what a claude that was waited for had stopped at. Pure: it takes what one look at the tab's pane showed and reads
nothing itself.

`launch_give_up` calls `read_stall` for the line of the error log, and `routes/agent_messages.py` tells a sender
`words_for_sender` of the same name. A result holds names and counts only, never words of the screen.

The words of the start-up windows are those of Claude Code's own dialogs (checked against version 2.1.358). A window
whose words are not listed here is still told apart from a screen that shows no window at all (`window-other`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from backend.permission_window.window_screen import ScreenKind, read_screen
from backend.terminal.prompt_detector import claude_tui_owns_screen

NO_TERMINAL = "no-terminal"
WINDOW_OTHER = "window-other"
NO_HOOK = "no-hook"
UNKNOWN_SCREEN = "unknown-screen"
COMMAND_RUNNING = "command-running"
NOT_TYPED = "not-typed"
COMMAND_EXITED = "command-exited"
UNKNOWN = "unknown"

#: The start-up windows that are known, by name: any one of the phrases on the screen is that window.
_WINDOW_PHRASES: dict[str, tuple[str, ...]] = {
    "trust": ("Quick safety check", "Yes, I trust this folder", "Yes, I trust this repository", "Trust this repository"),
    "login": ("Select login method", "Paste code here"),
    "resume-choice": ("Resume from summary (", "Resume full session as-is"),
    "bypass-accept": ("running in Bypass Permissions mode",),
    "theme": ("Choose the text style that looks best",),
    "api-key": ("Detected a custom API key",),
    "mcp": ("New MCP server found", "new MCP servers found"),
}
# What an interactive zsh writes when it could not run a command at all, with the exit status it then has. A command
# that ran and failed leaves no status on the screen.
_SHELL_ERRORS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^zsh: command not found: "), "127"),
    (re.compile(r"^zsh: no such file or directory: "), "127"),
    (re.compile(r"^zsh: permission denied: "), "126"),
)
#: How many of the last written lines are looked at for the shell's own error: it is right above the new prompt.
_SHELL_ERROR_LINES = 6
_UNKNOWN_EXIT = "unknown"
# Spaces and the side borders of a dialog: a phrase is found however a narrow pane broke it into lines.
_BETWEEN_WORDS = re.compile(r"[\s│┃]+")

_WORDS_FOR_SENDER: dict[str, str] = {
    NO_TERMINAL: "宛先の端末がありません",
    "window-trust": "起動の窓 (folder の信頼) で止まっています",
    "window-login": "起動の窓 (ログイン) で止まっています",
    "window-resume-choice": "起動の窓 (会話の開き直し方) で止まっています",
    "window-bypass-accept": "起動の窓 (許可を省くモードの確認) で止まっています",
    "window-theme": "起動の窓 (初回の設定) で止まっています",
    "window-api-key": "起動の窓 (API key の確認) で止まっています",
    "window-mcp": "起動の窓 (MCP server の確認) で止まっています",
    WINDOW_OTHER: "起動の窓で止まっています",
    NO_HOOK: "claude の画面は出ていますが、 起動の知らせが届いていません",
    COMMAND_RUNNING: "起動の命令が claude まで進んでいません",
    NOT_TYPED: "起動の命令が打たれていません",
    COMMAND_EXITED: "起動の命令が終わって shell に戻っています",
}


@dataclass(frozen=True)
class PaneLook:
    """What one look at a tab's pane showed. `shell_in_front` is whether the pane's shell itself holds the terminal (no
    command of it runs), None when that was not told; `front` is the name of the process in front; `screen` is the
    pane's text with the escapes removed, None when it was not read."""
    has_terminal: bool
    runs_claude: bool
    shell_in_front: bool | None = None
    front: str | None = None
    screen: str | None = None


@dataclass(frozen=True)
class Stall:
    """The name of what the launch stopped at (`why`), the exit status for `command-exited`, the known window whose words
    the screen holds, and how many lines of the screen are written (None when the screen was not read)."""
    why: str
    exit_status: str | None = None
    window: str | None = None
    line_count: int | None = None


def read_stall(look: PaneLook, typed: str) -> Stall:
    """What the launch stopped at, from the pane's `look` and what had been typed for it (`input_ready.typed_kind`)."""
    screen = look.screen or ""
    lines = [line for line in screen.split("\n") if line.strip()]
    window = _known_window(screen)
    line_count = None if look.screen is None else len(lines)

    def stall(why: str, exit_status: str | None = None) -> Stall:
        return Stall(why, exit_status, window, line_count)

    if not look.has_terminal:
        return stall(NO_TERMINAL)
    if look.runs_claude:
        return stall(UNKNOWN if look.screen is None else _claude_stall(screen, window))
    if look.shell_in_front is None:
        return stall(UNKNOWN)
    if not look.shell_in_front:
        return stall(COMMAND_RUNNING)
    if typed == "nothing":
        return stall(NOT_TYPED)
    return stall(COMMAND_EXITED, _exit_status(lines))


def words_for_sender(why: str) -> str | None:
    """The short reason a sender is told for the name `why`, None when the name says nothing a sender can use."""
    return _WORDS_FOR_SENDER.get(why)


def _claude_stall(screen: str, window: str | None) -> str:
    """A claude runs and has not announced itself. Its input box wins over the words of a window: a conversation it shows
    may quote them."""
    kind = read_screen(screen).kind
    if kind is ScreenKind.INPUT:
        return NO_HOOK
    if window is not None:
        return f"window-{window}"
    if kind is ScreenKind.WINDOW:
        return WINDOW_OTHER
    return NO_HOOK if claude_tui_owns_screen(screen) else UNKNOWN_SCREEN


def _known_window(screen: str) -> str | None:
    squashed = _BETWEEN_WORDS.sub("", screen)
    for name, phrases in _WINDOW_PHRASES.items():
        if any(_BETWEEN_WORDS.sub("", phrase) in squashed for phrase in phrases):
            return name
    return None


def _exit_status(lines: list[str]) -> str:
    for line in reversed(lines[-_SHELL_ERROR_LINES:]):
        for pattern, status in _SHELL_ERRORS:
            if pattern.match(line):
                return status
    return _UNKNOWN_EXIT
