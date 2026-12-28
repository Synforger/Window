"""An event as the writing of events needs it, read from the whole of Google's event resource: its version, whether it may
be changed here, its guests as Google holds them, its rooms and its video meeting. Pure. Used by `write_body.py` and
`backend/deck/service/calendar_write_service.py`.
"""
from __future__ import annotations

from typing import NamedTuple

from backend.google_calendar.calendar_change import CalendarChange, change_of
from backend.google_calendar.calendar_guest import is_room_address
from backend.google_calendar.plain_text import has_format

#: Why an event is read only here.
NOT_ORGANIZER = "not_organizer"
RECURRING = "recurring"
OTHER_KIND = "kind"
#: The `eventType` of an ordinary event (focus time, out of office and the like are other ones).
ORDINARY_EVENT_TYPE = "default"

ROOM_ASKED = "asked"
ROOM_ACCEPTED = "accepted"
ROOM_DECLINED = "declined"

MEETING_NONE = "none"
MEETING_MAKING = "making"
MEETING_READY = "ready"
MEETING_FAILED = "failed"


class WrittenRoom(NamedTuple):
    """A room of an event: its address, the name Google shows for it (the address when it shows none) and how far the
    request for it has come."""

    email: str
    name: str
    state: str


class WrittenEvent(NamedTuple):
    """One live event. `change` is what Deck's books keep of it, and `calendar_id` the calendar it is kept under, known only
    when this calendar organizes the event (its organizer's address is then the calendar's id). `attendees` is Google's own
    list, row by row, since a change replaces the whole of it."""

    change: CalendarChange
    etag: str
    calendar_id: str | None
    why_not: str | None
    attendees: list[dict]
    rooms: tuple[WrittenRoom, ...]
    guest_count: int
    meeting_state: str
    description_has_format: bool


def written_event_of(item: dict) -> WrittenEvent | None:
    """The event in `item`; None when it is not a whole live event (no id, version, start or end)."""
    change = change_of(item)
    etag = item.get("etag")
    if change is None or change.deleted or not isinstance(etag, str) or not etag:
        return None
    organizer = item.get("organizer")
    organizer = organizer if isinstance(organizer, dict) else {}
    ours = organizer.get("self") is True
    attendees = item.get("attendees")
    attendees = [row for row in attendees if isinstance(row, dict)] if isinstance(attendees, list) else []
    description = item.get("description")
    return WrittenEvent(
        change, etag, organizer.get("email") if ours else None, _why_not(item, ours), attendees,
        tuple(_room_of(row) for row in attendees if is_room(row) and isinstance(row.get("email"), str)),
        sum(1 for row in attendees if not is_room(row) and row.get("self") is not True),
        _meeting_state_of(item, change.meeting_url),
        isinstance(description, str) and has_format(description))


def is_room(attendee: dict) -> bool:
    """Whether a row of `attendees` is a meeting room."""
    address = attendee.get("email")
    return attendee.get("resource") is True or (isinstance(address, str) and is_room_address(address))


def _why_not(item: dict, ours: bool) -> str | None:
    if not ours:
        return NOT_ORGANIZER
    if item.get("eventType", ORDINARY_EVENT_TYPE) != ORDINARY_EVENT_TYPE:
        return OTHER_KIND
    if item.get("recurringEventId") or item.get("recurrence"):
        return RECURRING
    return None


def _room_of(row: dict) -> WrittenRoom:
    answer = row.get("responseStatus")
    state = answer if answer in (ROOM_ACCEPTED, ROOM_DECLINED) else ROOM_ASKED
    return WrittenRoom(row["email"], row.get("displayName") or row["email"], state)


def _meeting_state_of(item: dict, url: str | None) -> str:
    """Google makes a meeting after it has answered the write: its request says `pending` until the address is there."""
    conference = item.get("conferenceData")
    request = conference.get("createRequest") if isinstance(conference, dict) else None
    status = request.get("status") if isinstance(request, dict) else None
    code = status.get("statusCode") if isinstance(status, dict) else None
    if code == "pending":
        return MEETING_MAKING
    if url:
        return MEETING_READY
    return MEETING_FAILED if code == "failure" else MEETING_NONE
