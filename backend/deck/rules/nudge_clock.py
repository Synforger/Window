"""How long the patrol of the run leaves between two words about a row that does not move, and how long one write keeps a row from being told. The one
list of these spans; when the next word is due is worked out from the lines of the record. Pure. Used by `rules/run_state.py`, `rules/held_rows.py` and
`service/run_service.py`.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from backend.deck.event import Event
from backend.deck.rules.dates import parse_time

# From the word that a row may start (or its last sign) to the first telling again, then from one telling to the next, each counted from when the one
# before reached its tab. The last one holds for every later telling. Not measured yet: the first is two passes of the ten-minute patrol, so that a
# woken tab has read its startup files and handed rows to child tabs before it is told again.
INTERVALS = (timedelta(minutes=20), timedelta(hours=1), timedelta(hours=3))
# How long after the first telling again reached its tab a row that still does not move is shown as stuck.
STUCK_AFTER = INTERVALS[0]
# A tab at work is told of a row it holds in `doing` once nothing was written on the row for this long, and then at the last interval.
UNWRITTEN_AFTER = timedelta(hours=2)
# How long one write of the holder keeps the row from being told.
MARK_LASTS = timedelta(hours=24)


def interval_after(tellings: int) -> timedelta:
    """The span that follows `tellings` words already said again."""
    return INTERVALS[min(tellings, len(INTERVALS) - 1)]


def is_older(line: Event, span: timedelta, now: datetime) -> bool:
    """Whether `line` was written `span` or longer before `now`."""
    written = parse_time(line.at)
    return written is not None and now - written >= span
