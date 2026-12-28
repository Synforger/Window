"""One guest of an event of a calendar, as Google lists it, and how a meeting room is told from a person. Used by
`calendar_change.py` (what a read gives), `written_event.py`, `write_body.py` and `backend/deck/` (what Deck keeps and
what it lets the operator invite)."""
from __future__ import annotations

from typing import NamedTuple

#: What the address of a meeting room of a Google Workspace ends with.
ROOM_ADDRESS_SUFFIX = "@resource.calendar.google.com"


class CalendarGuest(NamedTuple):
    """A guest: the name the calendar shows for them and their address (either may be missing, never both), and their answer
    to the invitation as Google words it (`accepted`, `declined`, `tentative`, `needsAction`; None when it gives none)."""

    name: str | None
    email: str | None
    response: str | None


def is_room_address(address: str) -> bool:
    """Whether `address` is that of a meeting room, with something before the suffix and no blank in it."""
    name = address.removesuffix(ROOM_ADDRESS_SUFFIX)
    return name != address and bool(name) and "@" not in name and not any(letter.isspace() for letter in address)
