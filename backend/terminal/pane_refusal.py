"""When a message was last not typed into a tab because what its pane runs could not be read. The senders that refuse for
that write it here, and a sender that counts its tries reads it (`lost_resume/`): the answers of a send do not tell this
refusal from one whose claude did not come up. Kept in memory, since it is read right after the send it tells of.
"""
from __future__ import annotations

import time

_refused_at: dict[str, float] = {}


def note(session_id: str) -> None:
    """Nothing was typed into the tab just now: what its pane runs is not known."""
    _refused_at[session_id] = time.monotonic()


def since(session_id: str, started: float) -> bool:
    """Whether a send to the tab was refused so since `started` (`time.monotonic`)."""
    refused_at = _refused_at.get(session_id)
    return refused_at is not None and refused_at >= started
