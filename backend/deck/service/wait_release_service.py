"""Take the waits that have ended off their rows (`rules/ended_waits.py`): the row is to be taken up again, the record says by which rows its wait ended, a
row the operator asked for or answered goes into the run, and the tabs to tell are given back. Nothing is sent here. Called by `service/item_service.py`
inside the write that closes a row, and by `doors/run_door.py` on each pass of the patrol, which reaches the waits that ended another way.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Collection

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.notice import Notice
from backend.deck.rules import change_events, ended_waits, run_state
from backend.deck.rules.notices import unblocked_notice, with_release
from backend.deck.service import run_service
from backend.deck.store import event_log, item_rows, link_rows
from backend.deck.store.deck_database import DeckDatabase, book_name_of
from backend.deck.vocabulary import EventKind, State
from backend.deck.writer import CHECK_WRITER

# What a wait is written in, emptied when Deck takes it off.
_WAIT_OFF = {"waiting_on": None, "wait_condition": None, "next_check": None}


@dataclass(frozen=True, slots=True)
class Released:
    """The rows whose waits were taken off, and what that owes to tabs."""

    rows: frozenset[int] = frozenset()
    notices: tuple[Notice, ...] = ()


@dataclass(frozen=True, slots=True)
class _Ended:
    """The waits that have ended (the row, the rows whose closing ended its wait and the answer to read), with the lines and rows they were judged by."""

    waits: list[tuple[Item, list[int], ended_waits.Answer | None]]
    links: list[Link]
    rows: dict[int, Item]


def release(database: DeckDatabase) -> Released:
    """Take off every wait of the book that has ended. The book is held for a write only when one has."""
    with database.reading() as connection:
        if not _ended(connection, None).waits:
            return Released()
    now = database.now()
    with database.transaction() as connection:
        return release_within(connection, now, None)


def release_within(connection: sqlite3.Connection, now: str, item_ids: Collection[int] | None) -> Released:
    """`release` of the rows `item_ids` (every row for None) inside a transaction the caller holds."""
    if item_ids is not None and not item_ids:
        return Released()
    found = _ended(connection, item_ids)
    released: set[int] = set()
    notices: list[Notice] = []
    for item, ended, answer in found.waits:
        after = found.rows[item.id or 0] = _taken_off(connection, now, item, ended)
        released.add(item.id or 0)
        run_service.add_released_within(connection, now, item.id or 0, answer)
        if (notice := unblocked_notice(after, found.links, found.rows, found.rows[ended[0]].title)) is not None:
            notices.append(with_release(notice, answer.item_id if answer else None))
    return Released(frozenset(released), tuple(notices))


def _ended(connection: sqlite3.Connection, item_ids: Collection[int] | None) -> _Ended:
    """The waits among the rows `item_ids` that have ended. The records are read only of the rows that may be one by what the rows alone say, and of
    the rows they need."""
    links = link_rows.list_all(connection)
    rows = {item.id or 0: item for item in item_rows.list_for_waits(connection)}
    asked = rows.values() if item_ids is None else [rows[number] for number in sorted(item_ids) if number in rows]
    candidates = [item for item in asked if ended_waits.may_have_ended(item, links, rows)]
    if not candidates:
        return _Ended([], links, rows)
    read = {item.id or 0 for item in candidates}
    read |= {link.other_id for item in candidates for link in ended_waits.needed_lines(item, links) if link.other_id is not None}
    records: dict[int, list[Event]] = {}
    for event in event_log.read_of_rows(connection, read):
        records.setdefault(event.item_id, []).append(event)
    book = book_name_of(connection)
    waits = [(item, ended, ended_waits.answer_of(item, links, records))
             for item in candidates if (ended := ended_waits.ended_by(item, links, rows, records, book))]
    return _Ended(waits, links, rows)


def _taken_off(connection: sqlite3.Connection, now: str, item: Item, ended: list[int]) -> Item:
    after = item.with_changes(state=State.TODO, updated_at=now, **_WAIT_OFF)
    item_rows.replace(connection, after)
    event_log.append(connection, item.id or 0, now, CHECK_WRITER, EventKind.STATE_CHANGED,
                     {"from": item.state.value, "to": after.state.value, run_state.RELEASED_KEY: ended})
    for kind, details in change_events.field_events(item, after, frozenset(_WAIT_OFF)):
        event_log.append(connection, item.id or 0, now, CHECK_WRITER, kind, details)
    return after
