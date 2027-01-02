"""Holding the due day a tab writes to the line of `rules/due_reach.py`, inside the transaction of the write: a day it puts or moves later past
the line is refused, and a task it makes with no day is given the latest one. Called by `service/item_service.py`.
"""
from __future__ import annotations

import sqlite3
from typing import Sequence

from backend.deck.item import Item
from backend.deck.refused import Refused
from backend.deck.rules.dates import parse_date, parse_time
from backend.deck.rules.due_follows import OPERATOR_FOLLOW
from backend.deck.rules.due_reach import (DUE_BEYOND_CODE, day_beyond_reach, followed_of, is_held_to_reach, latest_due,
                                          rows_needed)
from backend.deck.service import estimate_hours_service
from backend.deck.store import item_rows, link_rows
from backend.deck.writer import CLIENT_WRITER_ID, Writer


def check_within(connection: sqlite3.Connection, now: str, writer: Writer, before: Item | None, after: Item) -> None:
    """Refuse `due_beyond_work:<latest day>` for a write of a tab that puts a due day, or moves it later, past the line. Called after the lines
    of the write are drawn. Not asked of the operator, of a tab that carries their words, or of what Deck writes by itself. A day a tab moves
    without their words is not the operator's, whatever `due_follows` still says."""
    if writer.answers_for_human or writer.is_check or writer.id == CLIENT_WRITER_ID:
        return
    old, new = parse_date(before.due) if before is not None else None, parse_date(after.due)
    if new is None or (old is not None and new <= old):
        return
    if (after.due_follows or "").strip() == OPERATOR_FOLLOW:
        after = after.with_changes(due_follows=None)
    items = {row.id: row for row in item_rows.list_all(connection)}
    needed = rows_needed(link_rows.list_of_item(connection, after.id or 0), items).get(after.id or 0, [])
    moment = parse_time(now)
    if moment is not None and (latest := day_beyond_reach(after, needed, moment, followed=followed_of(after, items))):
        raise Refused([f"{DUE_BEYOND_CODE}:{latest.isoformat()}"])


def with_reach_due(connection: sqlite3.Connection, now: str, writer: Writer, item: Item, *, named_due: str | None,
                   depends: Sequence[int], needed_by: int | None) -> Item:
    """The new row `item` with the due day Deck gives a task a tab makes without naming one (`named_due`): the latest day of the line, or the
    earlier of the due day of the row it is made for and the dates of the rows above it, those already past left out. Unchanged when there is
    no line."""
    moment = parse_time(now)
    if writer.is_human or named_due or not is_held_to_reach(item) or moment is None:
        return item
    items = {row.id: row for row in item_rows.list_all(connection)}
    # the hours the row will hold, which are not the ones its tab reads (`estimate_hours_service.py`)
    sized = item.with_changes(estimate_hours=estimate_hours_service.for_new_row(connection, now, writer, item).estimate_hours)
    latest = latest_due(sized, [items.get(number) for number in depends], moment, followed=followed_of(item, items))
    if latest is None:
        return item
    bounds = [items[needed_by].due] if needed_by in items else []
    for above in item_rows.ancestors_of(connection, item.parent_id):
        bounds += [above.due, above.deadline]
    today = moment.astimezone().date()
    earliest = min([latest, *(day for text in bounds if (day := parse_date(text)) is not None and day >= today)])
    return item.with_changes(due=earliest.isoformat())
