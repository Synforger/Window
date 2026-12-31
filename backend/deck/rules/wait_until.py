"""The time a waiting row starts by itself (`items.wait_until`, `tabs deck wait <id> --until`): the time a tab names, or the reset of the usage window of
the holder's account that is nearer its limit, and whether such a window moved its reset further on while it is still at its line. Pure: it is given the
rows of the rate-limit log and the time. Used by `doors/until_door.py` (what `--until` names, and whether a window moved on) and `service/run_service.py` (the write and the look of the patrol).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from backend.deck.rules.dates import format_time, parse_time
from backend.usage.limit_state import WINDOWS, latest_account_row

# What is written for `--until` in place of a time: wait for the usage window to come back.
WINDOW_WORD = "window"
# The line of a window that no hold rule gives one: the usage that stops a tab.
FULL_PCT = 100
# The key of the line that writes `wait_until` for a window: whose window the time is the reset of, so that the patrol can read it again.
UNTIL_WINDOW_KEY = "until_window"


@dataclass(frozen=True, slots=True)
class Until:
    """What a row is to wait for: the time (ISO 8601, UTC) and, for the reset of a usage window, the account and the window it was read from."""

    time: str
    window: dict[str, str] | None = None


@dataclass(frozen=True, slots=True)
class Window:
    """A usage window of an account: its name (the field of its percentage), how much of it is used and when it comes back (ISO 8601, UTC)."""

    name: str
    used_pct: float
    resets_at: str


def time_of(words: str) -> str | None:
    """The time `words` name as it is kept (ISO 8601, UTC, whole seconds); None for words that are no time with its offset."""
    try:
        moment = datetime.fromisoformat(words.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return None if moment.tzinfo is None else format_time(moment)


def is_reached(wait_until: str, now: datetime) -> bool:
    moment = parse_time(wait_until)
    return moment is not None and moment <= now


def _windows_to_come(rows: Iterable[dict], account_id: str, now: datetime) -> list[Window]:
    """The windows of the newest row of the account that have a percentage and a reset time still to come."""
    row = latest_account_row(rows, account_id) or {}
    found: list[Window] = []
    for pct_field, reset_field in WINDOWS:
        pct, resets_at = row.get(pct_field), row.get(reset_field)
        if isinstance(pct, (int, float)) and isinstance(resets_at, (int, float)) and resets_at > now.timestamp():
            found.append(Window(pct_field, float(pct), format_time(datetime.fromtimestamp(resets_at, timezone.utc))))
    return found


def nearer_window(rows: Iterable[dict], account_id: str, now: datetime) -> Window | None:
    """The window of the account that is used the most among those still to come back; None when the log says nothing of one."""
    return max(_windows_to_come(rows, account_id, now), key=lambda window: window.used_pct, default=None)


def moved_on(rows: Iterable[dict], account_id: str, name: str, lines: dict[str, int], wait_until: str, now: datetime) -> str | None:
    """The later time the window `name` comes back at, when it is still at its line (`lines`, by window; `FULL_PCT` for one it does not give); None when
    the wait is over."""
    stored = parse_time(wait_until)
    for window in _windows_to_come(rows, account_id, now):
        later = parse_time(window.resets_at)
        if window.name == name and window.used_pct >= lines.get(name, FULL_PCT) and stored is not None and later is not None and later > stored:
            return window.resets_at
    return None
