"""The bodies typed into each tab whose row has not been seen in the tab's record.

Claude Code writes the queueing of a text that comes before its answer has begun without the text, so such a row is
known to be a message's only when no other body could be it. `routes._send_body` notes each body it types;
`receipt.confirm_taken` asks whether a message's body is the only one there could be, and settles the bodies once it saw
the message's row. Kept in memory: what a person types at the terminal, and what a backend before this one typed, is not
in it.
"""
from __future__ import annotations

import time

# How long a body is kept: far longer than the window any caller asks about, so that the table does not grow.
_KEPT_SEC = 600.0
# When each body was typed (`time.time()`, the clock the record's rows are written by), per tab, oldest first.
_typed: dict[str, list[float]] = {}


def note(session_id: str) -> None:
    """A body is about to be typed into the tab."""
    now = time.time()
    _typed[session_id] = [at for at in _typed.get(session_id, []) if at > now - _KEPT_SEC] + [now]


def drop_last(session_id: str) -> None:
    """The body noted last was not typed after all."""
    if _typed.get(session_id):
        _typed[session_id].pop()


def is_alone(session_id: str, since: float, window_sec: float) -> bool:
    """Whether the one body typed at `since` or later is the only one of the tab that is not settled and was typed no
    longer than `window_sec` before `since`."""
    near = [at for at in _typed.get(session_id, []) if at >= since - window_sec]
    return len(near) == 1 and near[0] >= since


def settle(session_id: str, since: float) -> None:
    """The row of the body typed at `since` or later was seen: Claude has read it, and with it what was typed before.
    When more than one body was typed since, which was seen is not known, and they stay."""
    later = [at for at in _typed.get(session_id, []) if at >= since]
    _typed[session_id] = [] if len(later) == 1 else later
