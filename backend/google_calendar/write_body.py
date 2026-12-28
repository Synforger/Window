"""What is sent to Google for an event the operator writes. Pure. Used by
`backend/deck/service/calendar_write_service.py`.

The fields are the operator's, already checked: `title`, `start`, `end`, `all_day`, `location`, `description` (plain text),
`room` (the address of one room, or None) and `meet`. A change holds only the fields to change (with `all_day` beside a
`start` or an `end`), since Google leaves what is not sent as it is.
"""
from __future__ import annotations

from backend.google_calendar.plain_text import html_of
from backend.google_calendar.written_event import MEETING_FAILED, MEETING_NONE, ROOM_DECLINED, WrittenEvent, is_room

#: Who Google tells of a write (`sendUpdates`): every guest, or no one.
SEND_TO_ALL = "all"
SEND_TO_NONE = "none"
MEET_SOLUTION = "hangoutsMeet"
#: The fields of a text that are not sent when the event already says the same.
_TEXT_FIELDS = ("title", "location", "description")


def send_updates_for(guest_count: int) -> str:
    """Tell the guests of a write when there is a person among them besides the operator."""
    return SEND_TO_ALL if guest_count > 0 else SEND_TO_NONE


def insert_body(event_id: str, fields: dict) -> dict:
    """The event to add under the id `event_id`, which also names the request for its meeting."""
    body: dict = {"id": event_id, "summary": fields["title"]}
    for name in ("start", "end"):
        body[name] = {_time_key(fields["all_day"]): fields[name]}
    if fields.get("location") is not None:
        body["location"] = fields["location"]
    if fields.get("description") is not None:
        body["description"] = html_of(fields["description"])
    if fields.get("room") is not None:
        body["attendees"] = [_room_row(fields["room"])]
    if fields.get("meet"):
        body["conferenceData"] = _meet_request(event_id)
    return body


def patch_body(fields: dict, current: WrittenEvent, request_id: str) -> dict:
    """What to change of `current` so that it says `fields`; empty when it says them already. `request_id` names the request
    for a meeting it asks for. The rows of the people among the guests are sent back as Google gave them."""
    said = {"title": current.change.title, "location": current.change.location, "description": current.change.description}
    body: dict = {}
    for name in _TEXT_FIELDS:
        if name in fields and fields[name] != said[name]:
            value = fields[name]
            key = "summary" if name == "title" else name
            body[key] = html_of(value) if name == "description" and value is not None else value
    for name in ("start", "end"):
        if name in fields:
            body[name] = _time_in_place(fields[name], fields["all_day"])
    if "room" in fields and (rows := _attendees_with_room(current.attendees, fields["room"])) is not None:
        body["attendees"] = rows
    if "meet" in fields:
        if fields["meet"] and current.meeting_state in (MEETING_NONE, MEETING_FAILED):
            body["conferenceData"] = _meet_request(request_id)
        elif not fields["meet"] and current.meeting_state != MEETING_NONE:
            body["conferenceData"] = None
    return body


def _time_key(all_day: bool) -> str:
    return "date" if all_day else "dateTime"


def _time_in_place(value: str, all_day: bool) -> dict:
    """A start or an end over the one the event has: the field of the other form is cleared, since an event of whole days
    may become a timed one and back."""
    return {_time_key(all_day): value, _time_key(not all_day): None}


def _attendees_with_room(attendees: list[dict], room: str | None) -> list[dict] | None:
    """The guests with `room` as their only room (none for None); None when they are so already. A room that declined and is
    chosen again is asked again."""
    rooms = [row for row in attendees if is_room(row)]
    wanted = [] if room is None else [room]
    if [row.get("email") for row in rooms] == wanted and not any(row.get("responseStatus") == ROOM_DECLINED for row in rooms):
        return None
    kept = next((row for row in rooms
                 if row.get("email") == room and row.get("responseStatus") != ROOM_DECLINED), None)
    people = [row for row in attendees if not is_room(row)]
    return people if room is None else [*people, kept or _room_row(room)]


def _room_row(address: str) -> dict:
    return {"email": address, "resource": True}


def _meet_request(request_id: str) -> dict:
    return {"createRequest": {"requestId": request_id, "conferenceSolutionKey": {"type": MEET_SOLUTION}}}
