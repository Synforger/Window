"""Free the rows that what they waited for has closed (`rules/ended_waits.py`). A wait that ended is taken off its row, which is to be taken up again, and
the record says by which rows. A freed row, one that was never put to wait too, goes into the run when `run_service.add_freed_within` says so, and the
tabs to tell are given back. Nothing is sent here. Called by `service/item_service.py` inside the write that closes a row, and by `doors/run_door.py` on
each pass of the patrol, which takes off the waits that ended another way.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.notice import Notice
from backend.deck.rules import change_events, ended_waits, run_state
from backend.deck.rules.notices import unblocked_notice, with_marks
from backend.deck.rules.prerequisites import holds_back
from backend.deck.rules.required_fields import is_blank
from backend.deck.service import run_service
from backend.deck.store import event_log, item_rows, link_rows
from backend.deck.store.deck_database import DeckDatabase, book_name_of
from backend.deck.vocabulary import EventKind, Level, LinkKind, State
from backend.deck.writer import CHECK_WRITER

# What a wait is written in, emptied when Deck takes it off.
_WAIT_OFF = {"waiting_on": None, "wait_condition": None, "next_check": None}


@dataclass(frozen=True, slots=True)
class Released:
    """The rows whose waits were taken off and what that owes to tabs; `answers` names, by number, the row whose answer a freed row that did not wait is
    to read first."""

    rows: frozenset[int] = frozenset()
    notices: tuple[Notice, ...] = ()
    answers: Mapping[int, int] = field(default_factory=dict)


def release(database: DeckDatabase) -> Released:
    """Take off every wait of the book that has ended. The book is held for a write only when one has."""
    with database.reading() as connection:
        links, rows = link_rows.list_all(connection), _rows(connection)
        if not _ended(connection, links, rows, rows.values()):
            return Released()
    now = database.now()
    with database.transaction() as connection:
        links, rows = link_rows.list_all(connection), _rows(connection)
        return _release(connection, now, _ended(connection, links, rows, rows.values()), [], links, rows)


def release_within(connection: sqlite3.Connection, now: str, closed_id: int, links: Sequence[Link], rows: dict[int, Item]) -> Released:
    """Free the rows that waited for the row `closed_id`, inside the transaction that closed it: by a line, by the words of their wait, or as rows not
    taken up that needed it last. `rows` are the rows of the book as they are after the close (`item_rows.list_for_waits`); freed ones are changed in it."""
    needing = {link.item_id for link in links if link.kind is LinkKind.DEPENDS and link.other_id == closed_id}
    book = book_name_of(connection)
    asked = [row for number, row in rows.items() if row.state is State.WAITING
             and (number in needing or (not ended_waits.needed_lines(row, links) and closed_id in ended_waits.rows_in_words(row, book)))]
    waiting = _ended(connection, links, rows, asked)
    idle = [rows[number] for number in sorted(needing) if number in rows and _is_next(rows[number], links, rows)]
    return _release(connection, now, waiting, [(row, closed_id) for row in idle], links, rows)


def _rows(connection: sqlite3.Connection) -> dict[int, Item]:
    return {item.id or 0: item for item in item_rows.list_for_waits(connection)}


def _is_next(row: Item, links: Sequence[Link], rows: Mapping[int, Item]) -> bool:
    """Whether `row` is a task not taken up, outside the run, that waits for nothing now."""
    return (row.level is Level.TASK and row.state is State.TODO and row.run_at is None and is_blank(row.waiting_on)
            and not holds_back(row, links, rows))


def _records(connection: sqlite3.Connection, items: Iterable[Item], links: Sequence[Link], book: str) -> dict[int, list[Event]]:
    """The records of `items` and of the rows they need or name."""
    read: set[int] = set()
    for item in items:
        needed = (link.other_id for link in ended_waits.needed_lines(item, links) if link.other_id is not None)
        read |= {item.id or 0, *needed, *ended_waits.rows_in_words(item, book)}
    records: dict[int, list[Event]] = {}
    for event in event_log.read_of_rows(connection, read):
        records.setdefault(event.item_id, []).append(event)
    return records


def _ended(connection: sqlite3.Connection, links: Sequence[Link], rows: Mapping[int, Item], asked: Iterable[Item]) -> list[tuple[Item, list[int]]]:
    """The rows of `asked` whose wait has ended, each with the rows whose closing ended it. The records are read only of the rows that may be one by what
    the rows alone say, and of the rows they need or name."""
    book = book_name_of(connection)
    candidates = [item for item in asked if ended_waits.may_have_ended(item, links, rows, book)]
    if not candidates:
        return []
    records = _records(connection, candidates, links, book)
    return [(item, ended) for item in candidates if (ended := ended_waits.ended_by(item, links, rows, records, book))]


def _release(connection: sqlite3.Connection, now: str, waiting: Sequence[tuple[Item, list[int]]], idle: Sequence[tuple[Item, int]],
             links: Sequence[Link], rows: dict[int, Item]) -> Released:
    """Take off the waits of `waiting`, and put into the run what of those and of `idle` (rows that did not wait, each with the row just closed) goes in."""
    if not waiting and not idle:
        return Released()
    book = book_name_of(connection)
    records = _records(connection, [*(item for item, _ in waiting), *(item for item, _ in idle)], links, book)
    answer_of = {item.id or 0: ended_waits.answer_of(ended_waits.lines_drawn(item, links, records, book), records)
                 for item, _ in (*waiting, *idle)}
    freed: list[run_service.Freed] = [(item.id or 0, ended, answer_of[item.id or 0]) for item, ended in waiting]
    freed += [(item.id or 0, [closed_id], answer_of[item.id or 0]) for item, closed_id in idle]
    for item, ended in waiting:
        rows[item.id or 0] = _taken_off(connection, now, item, ended, by_words=not ended_waits.needed_lines(item, links))
    run_service.add_freed_within(connection, now, freed)
    notices: list[Notice] = []
    for item, ended in waiting:
        if (notice := unblocked_notice(rows[item.id or 0], links, rows, rows[ended[0]].title)) is not None:
            answer = answer_of[item.id or 0]
            notices.append(with_marks(notice, released=True, answered=answer.item_id if answer else None))
    answers = {item.id or 0: answer.item_id for item, _ in idle if (answer := answer_of[item.id or 0]) is not None}
    return Released(frozenset(item.id or 0 for item, _ in waiting), tuple(notices), answers)


def _taken_off(connection: sqlite3.Connection, now: str, item: Item, ended: list[int], *, by_words: bool) -> Item:
    after = item.with_changes(state=State.TODO, updated_at=now, **_WAIT_OFF)
    item_rows.replace(connection, after)
    event_log.append(connection, item.id or 0, now, CHECK_WRITER, EventKind.STATE_CHANGED,
                     {"from": item.state.value, "to": after.state.value, run_state.RELEASED_KEY: ended,
                      **({run_state.BY_WORDS_KEY: True} if by_words else {})})
    for kind, details in change_events.field_events(item, after, frozenset(_WAIT_OFF)):
        event_log.append(connection, item.id or 0, now, CHECK_WRITER, kind, details)
    return after
