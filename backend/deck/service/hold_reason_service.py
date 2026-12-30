"""The judgement of `rules/hold_reason.py` on a write of a row, inside the transaction of that write: the record says whether the operator asked for the row. Called
by `service/item_service.py`.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from backend.deck.item import Item
from backend.deck.refused import Refused
from backend.deck.rules.approval_line import requester_of
from backend.deck.rules.dates import parse_time
from backend.deck.rules.hold_reason import hold_reason_problems
from backend.deck.store import event_log
from backend.deck.writer import Writer


def check_within(connection: sqlite3.Connection, writer: Writer, before: Item | None, after: Item, given: Any, *, now: str) -> None:
    """Raise `Refused` when the write that made `after` out of `before` (`None` for a row that is made) has to say why the row is held and does not. `given` is
    the reason the write carries (None when it names none); `now` is the time of the write, whose day on this machine is the today the days of the row are
    compared with. Asked once the lines of the write are in the record."""
    written = parse_time(now)
    assert written is not None
    requester = requester_of(event_log.read(connection, after.id))
    problems = hold_reason_problems(before, after, writer=writer, asked_by_operator=requester is not None and requester.human,
                                    given=given if isinstance(given, str) else None, today=written.astimezone().date())
    if problems:
        raise Refused(problems)
