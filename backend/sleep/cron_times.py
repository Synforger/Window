"""When a cron expression fires, as Claude Code's `CronCreate` reads one: five fields (minute, hour, day of month,
month, day of week) with `*`, numbers, ranges, steps and lists, in the time of this machine. No names (`MON`) and none
of `L`, `W`, `?`. Pure. Used by `bookings.py`."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

# The lowest and highest value of each field, in the order they are written. 7 is Sunday, as 0 is.
_FIELD_BOUNDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
_PART = re.compile(r"(?:(\*)|(\d+)(?:-(\d+))?)(?:/(\d+))?")
# How far ahead a fire is looked for (= over the four years between two 29ths of February).
_SEARCH_DAYS = 5 * 366


def first_fire_after(expression: str, after: float) -> float | None:
    """The first time (unix seconds) `expression` fires later than `after`; None when it cannot be read or does not
    fire within `_SEARCH_DAYS`."""
    fields = expression.split()
    if len(fields) != len(_FIELD_BOUNDS):
        return None
    values = [_values(field, low, high) for field, (low, high) in zip(fields, _FIELD_BOUNDS)]
    if any(value is None for value in values):
        return None
    minutes, hours, days, months, weekdays = values
    weekdays = frozenset(weekday % 7 for weekday in weekdays)
    # When both day fields are limited, a date that either of them names fires (= vixie cron).
    either_day = not fields[2].startswith("*") and not fields[4].startswith("*")

    def fires_on(day: date) -> bool:
        if day.month not in months:
            return False
        named = (day.day in days, day.isoweekday() % 7 in weekdays)
        return any(named) if either_day else all(named)

    start = datetime.fromtimestamp(after).replace(second=0, microsecond=0) + timedelta(minutes=1)
    for offset in range(_SEARCH_DAYS):
        day = start.date() + timedelta(days=offset)
        if not fires_on(day):
            continue
        for hour in sorted(hours):
            for minute in sorted(minutes):
                at = datetime.combine(day, time(hour, minute))
                if at >= start:
                    return at.timestamp()
    return None


def _values(field: str, low: int, high: int) -> frozenset[int] | None:
    """The values one field names, None when it cannot be read or names one outside `low`..`high`."""
    found: set[int] = set()
    for part in field.split(","):
        matched = _PART.fullmatch(part)
        if matched is None:
            return None
        star, first_text, last_text, step_text = matched.groups()
        first = low if star else int(first_text)
        last = high if star or (step_text and not last_text) else int(last_text or first_text)
        step = int(step_text or 1)
        if step < 1 or not low <= first <= last <= high:
            return None
        found.update(range(first, last + 1, step))
    return frozenset(found)
