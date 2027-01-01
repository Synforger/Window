"""Which tab wrote a row last, read from its record: what says on which machine a row is worked (where its notices go, and
whose table of accounts speaks for it).

Pure. Used by `doors/notice_relay/notice_route.py`, `doors/account_tables.py` and `service/spent_service.py`.
"""
from __future__ import annotations

from collections.abc import Sequence

from backend.deck.event import Event
from backend.deck.rules.guest_log import is_guest_line
from backend.deck.vocabulary import EventKind, WriterKind
from backend.deck.writer import CHECK_WRITER_ID

# The key of a line of the record that an older Deck wrote for the verdict of one who looked at a row.
_VERDICT_KEY = "verdict"


def last_tab_writer(events: Sequence[Event]) -> str | None:
    """The id the last tab that wrote the row put in the record (`events` oldest first); None when only the operator and Deck's own look wrote. The line that says a wait ended is
    written onto the row by the tab that finished what it waited on, a verdict in the record of an older row by the tab that looked at it, and a guest's entry of work by a tab of a tier
    that does not hold the row, so none of them says who holds the row and all are passed over."""
    for event in reversed(events):
        if (event.writer_kind is WriterKind.TAB and event.writer_id != CHECK_WRITER_ID and event.kind is not EventKind.DEPENDENCY_RESOLVED
                and _VERDICT_KEY not in event.payload and not is_guest_line(event)):
            return event.writer_id
    return None
