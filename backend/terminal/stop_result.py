"""The answer of stopping the claude of a tab (`tab_stop.py`). Its callers either ask only whether the tab was stopped
(the value is true for that alone) or, for a move, why it was not."""
from __future__ import annotations

from enum import Enum


class StopResult(Enum):
    """How a stop ended."""

    STOPPED = "stopped"
    PANE_UNKNOWN = "pane_unknown"    # what the pane runs could not be read: nothing was touched
    NOT_STOPPED = "not_stopped"      # the claude outlived a kill, or the tmux session was not seen to be gone

    def __bool__(self) -> bool:
        return self is StopResult.STOPPED
