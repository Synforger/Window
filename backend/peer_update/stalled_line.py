"""Which of the repositories left behind the screen shows: the line each one has to pass, and their order.

Called by `routes/platform_update.py`. A pure judgement: it reads no file and no clock.
"""
from __future__ import annotations

from backend.peer_update.stalled_record import Stalled

#: The words of `why` that mend by waiting. Every other word, also one this backend does not know, is a failure.
WAITING_WHYS = frozenset({"ci-pending", "restart-waiting"})
#: A failure is shown once the repository has been behind for this long.
FAILURE_SHOWN_AFTER_SEC = 60 * 60
#: A wait is shown only after this long: it usually ends by itself.
WAITING_SHOWN_AFTER_SEC = 3 * 60 * 60


def over_line(stalled: list[Stalled], *, now: float) -> list[Stalled]:
    """Those behind for as long as their line or longer at `now` (epoch seconds), the longest behind first."""
    shown = [entry for entry in stalled if now - entry.since_epoch >= _line_of(entry.why)]
    return sorted(shown, key=lambda entry: (entry.since_epoch, entry.repo))


def _line_of(why: str) -> int:
    return WAITING_SHOWN_AFTER_SEC if why in WAITING_WHYS else FAILURE_SHOWN_AFTER_SEC
