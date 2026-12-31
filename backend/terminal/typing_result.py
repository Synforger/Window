"""How far keys typed into a tab's pane got (`runner.tmux_send_keys_result`). Used where typing again matters: a launch
is typed again only while nothing of it can be in the pane."""
from __future__ import annotations

from enum import Enum


class TypingResult(Enum):
    """The answer of a typing."""

    TYPED = "typed"
    NOT_TYPED = "not_typed"      # the terminal was not seen: nothing went in, so typing again cannot arrive twice
    UNKNOWN = "unknown"          # a `send-keys` failed or gave no answer: the keys may be in the pane
