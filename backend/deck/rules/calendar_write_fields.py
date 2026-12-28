"""What the operator may write into an event of a Google calendar. Pure. Used by `service/calendar_write_service.py`.

The fields are those of the screen: `title`, `start`, `end`, `all_day`, `location`, `description`, `room` and `meet`. A
new event holds them all (those left out are empty), a change only those it changes. A fault names the one field that is
wrong (`BadField`).
"""
from __future__ import annotations

import re

from backend.deck.rules.calendar_times import time_faults
from backend.google_calendar.calendar_guest import is_room_address

#: The id the screen gives a new event: 32 hexadecimal digits (within what Google takes: 5 to 1024 of `0-9a-v`).
_NEW_ID = re.compile(r"[0-9a-f]{32}")
#: What the id of an event may be made of, so that it stays one part of the address it is asked at.
_EVENT_ID = re.compile(r"[A-Za-z0-9_-]{1,1024}")
_TIME_FIELDS = {"invalid_time:starts_at": "start", "invalid_time:ends_at": "end", "end_before_start": "end"}


class BadField(Exception):
    """A field of the request is wrong."""

    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


def is_event_id(event_id: str) -> bool:
    return _EVENT_ID.fullmatch(event_id) is not None


def new_event_fields(event_id: str, given: dict) -> dict:
    """The fields of a new event under `event_id`, every one of them, as they are written. Raises `BadField`."""
    if _NEW_ID.fullmatch(event_id) is None:
        raise BadField("id")
    fields = checked_fields({"location": None, "description": None, "room": None, "meet": False, **given})
    for name in ("title", "start", "end", "all_day"):
        if name not in fields:
            raise BadField(name)
    _check_times(fields["start"], fields["end"], fields["all_day"])
    return fields


def checked_fields(given: dict) -> dict:
    """`given` with each field in the form it is written in (texts without blank ends, an empty one None). The start and the
    end are judged apart (`timed_fields`). Raises `BadField`."""
    fields: dict = {}
    for name, value in given.items():
        if name in ("all_day", "meet"):
            if not isinstance(value, bool):
                raise BadField(name)
        elif name in ("title", "start", "end"):
            if not isinstance(value, str) or not value.strip():
                raise BadField(name)
            value = value.strip()
        elif name in ("location", "description", "room"):
            if value is not None and not isinstance(value, str):
                raise BadField(name)
            value = (value or "").replace("\r\n", "\n").strip() or None
            if name == "room" and value is not None and not is_room_address(value):
                raise BadField(name)
        else:
            raise BadField(name)
        fields[name] = value
    return fields


def timed_fields(fields: dict, start: str, end: str, all_day: bool) -> dict:
    """The checked fields of a change on an event that runs from `start` to `end` (`all_day`: whole days), ready to write:
    a change of the start or the end is judged with the one that stays, and both are needed to go from whole days to times
    or back. `all_day` is left in only beside a start or an end. Raises `BadField`."""
    to_all_day = fields.get("all_day", all_day)
    rest = {name: value for name, value in fields.items() if name != "all_day"}
    if to_all_day != all_day:
        for name in ("start", "end"):
            if name not in fields:
                raise BadField(name)
    if "start" not in fields and "end" not in fields:
        return rest
    _check_times(fields.get("start", start), fields.get("end", end), to_all_day)
    return {**rest, "all_day": to_all_day}


def _check_times(start: str, end: str, all_day: bool) -> None:
    faults = time_faults(start, end, all_day)
    if faults:
        raise BadField(_TIME_FIELDS[faults[0]])
