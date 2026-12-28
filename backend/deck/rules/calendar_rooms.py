"""The rooms to offer for an event: those the events of a book have had among their guests. Pure. Used by
`service/calendar_write_service.py`.
"""
from __future__ import annotations

from backend.google_calendar.calendar_guest import CalendarGuest, is_room_address


def rooms_of(guest_lists: list[tuple[CalendarGuest, ...]]) -> list[tuple[str, str]]:
    """The address and name of each room among `guest_lists`, once each, in the order first met (the lists come the latest
    first). A room that no list names goes by its address."""
    names: dict[str, str | None] = {}
    for guests in guest_lists:
        for guest in guests:
            if guest.email and is_room_address(guest.email):
                names[guest.email] = names.get(guest.email) or guest.name
    return [(address, name or address) for address, name in names.items()]
