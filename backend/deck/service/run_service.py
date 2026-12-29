"""Put rows into the operator's run and take them out (`items.run_at`), and keep, as lines of the record, when their holders were told to start. Every choice of
what to write is made inside one transaction, so a press, the end of a wait and the patrol do not tell the same row to start twice. Nothing is sent here: the
caller sends what it is given. Called by `doors/run_door.py` and `doors/notice_sender.py`.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.notice import Notice
from backend.deck.rules import run_state
from backend.deck.rules.dates import parse_time
from backend.deck.rules.done_news import seen_lines
from backend.deck.store import event_log, item_rows, link_rows, pending_notice_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import CLOSED_STATES, EventKind, LinkKind, NoticeKind, State
from backend.deck.writer import CHECK_WRITER, Writer


@dataclass(frozen=True, slots=True)
class Call:
    """A row whose holder (`tier`) is owed a word of the run."""

    item_id: int
    tier: str


@dataclass(frozen=True, slots=True)
class Pressed:
    started: tuple[int, ...]
    refused: tuple[tuple[int, str], ...]
    calls: tuple[Call, ...]
    #: A stop still owed that named a row pressed again, written again for the other rows it names.
    replacements: tuple[Notice, ...] = ()


@dataclass(frozen=True, slots=True)
class Stopped:
    """`working` and `queued` are the stopped rows their holders must hear of (begun, or told to begin); `replacements` are the notices still owed
    about other rows, written again without the stopped ones."""

    stopped: tuple[int, ...]
    working: tuple[Call, ...]
    queued: tuple[Call, ...]
    replacements: tuple[Notice, ...]


@dataclass(frozen=True, slots=True)
class Patrolled:
    to_start: tuple[Call, ...] = ()
    to_nudge: tuple[Call, ...] = ()
    stuck: tuple[int, ...] = ()


class _Board:
    """The rows and lines of a book as one transaction or read sees them."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._records: dict[int, list[Event]] = {}
        self.items: dict[int, Item] = {item.id or 0: item for item in item_rows.list_all(connection)}
        #: The numbers of the rows a list shows (a hidden row is read only as something another row needs).
        self.shown = frozenset(self.items)
        self.links = link_rows.list_all(connection)
        for link in self.links:
            if link.kind is LinkKind.DEPENDS and link.other_id is not None and link.other_id not in self.items:
                if (hidden := item_rows.get(connection, link.other_id)) is not None:
                    self.items[link.other_id] = hidden

    def record(self, item_id: int) -> list[Event]:
        if item_id not in self._records:
            self._records[item_id] = event_log.read(self._connection, item_id)
        return self._records[item_id]

    def trace(self, item: Item) -> run_state.Trace:
        needed = [link.other_id for link in self.links
                  if link.kind is LinkKind.DEPENDS and link.item_id == item.id and link.other_id is not None]
        return run_state.trace(self.record(item.id or 0), [self.record(other_id) for other_id in needed])

    def note(self, item_id: int, now: str, word: str) -> None:
        """Write a line of the run on the row (Deck's own, which is no touch of the row)."""
        event_log.append(self._connection, item_id, now, CHECK_WRITER, EventKind.PATROLLED, {run_state.RUN_KEY: word})
        self._records.pop(item_id, None)

    def set_run_at(self, item: Item, now: str, writer: Writer, run_at: str | None) -> Item:
        after = item.with_changes(run_at=run_at, updated_at=now)
        item_rows.replace(self._connection, after)
        event_log.append(self._connection, item.id or 0, now, writer, EventKind.FIELDS_CHANGED, {"run_at": {"from": item.run_at, "to": run_at}})
        self.items[item.id or 0] = after
        self._records.pop(item.id or 0, None)
        return after


def press(database: DeckDatabase, writer: Writer, item_ids: Sequence[int]) -> Pressed:
    """Put the rows into the run. → the rows put in, the ones refused each with its code, and the holders to tell to start now (the rows whose waits are
    over; the rest are told when theirs end)."""
    now = database.now()
    started: list[int] = []
    refused: list[tuple[int, str]] = []
    calls: list[Call] = []
    with database.transaction() as connection:
        board = _Board(connection)
        for item_id in dict.fromkeys(item_ids):
            item = board.items.get(item_id) if item_id in board.shown else None
            code = "not_found" if item is None else run_state.refusal(item, board.links)
            if code is not None:
                refused.append((item_id, code))
                continue
            board.set_run_at(item, now, writer, now)
            started.append(item_id)
        for item_id in started:
            item = board.items[item_id]
            if run_state.ready(item, board.links, board.items):
                board.note(item_id, now, run_state.TOLD)
                calls.append(Call(item_id, run_state.holder_of(item) or ""))
        replacements = _withdraw_stops(connection, now, set(started))
    return Pressed(tuple(started), tuple(refused), tuple(calls), tuple(replacements))


def stop(database: DeckDatabase, writer: Writer, item_ids: Sequence[int]) -> Stopped:
    """Take the rows that are not done out of the run, and withdraw the notices still owed that would start them."""
    now = database.now()
    stopped: list[int] = []
    working: list[Call] = []
    queued: list[Call] = []
    with database.transaction() as connection:
        board = _Board(connection)
        told: set[int] = set()
        for item_id in dict.fromkeys(item_ids):
            item = board.items.get(item_id) if item_id in board.shown else None
            if item is None or item.run_at is None or item.state is State.DONE:
                continue
            found = board.trace(item)
            tier = run_state.holder_of(item)
            if tier is not None and item.state not in CLOSED_STATES:
                if item.state is State.DOING or found.taken_up:
                    working.append(Call(item_id, tier))
                elif found.told is not None:
                    told.add(item_id)
                    queued.append(Call(item_id, tier))
            board.set_run_at(item, now, writer, None)
            stopped.append(item_id)
        unsent, replacements = _withdraw_owed(connection, now, set(stopped))
    # a row whose start never reached its holder is not mentioned to it
    queued = [call for call in queued if call.item_id not in unsent]
    return Stopped(tuple(stopped), tuple(working), tuple(queued), tuple(replacements))


def _withdraw_owed(connection: sqlite3.Connection, now: str, stopped: set[int]) -> tuple[set[int], list[Notice]]:
    """Give up the owed notices that would start a stopped row. → the stopped rows whose start was still owed, and those notices written again for the rest."""
    unsent: set[int] = set()
    replacements: list[Notice] = []
    for pending in pending_notice_rows.list_open(connection):
        notice = pending.notice
        if not run_state.asks_to_start(notice):
            continue
        is_list = notice.kind in (NoticeKind.RUN_START, NoticeKind.RUN_NUDGE)
        numbers = run_state.numbers_of(notice.detail) if is_list else [notice.item_id]
        if not stopped & set(numbers):
            continue
        pending_notice_rows.give_up(connection, pending.id, now)
        unsent |= stopped & set(numbers)
        kept = [number for number in numbers if number not in stopped]
        if not is_list:
            replacements.append(run_state.without_start_mark(notice))
        elif kept:
            replacements.append(Notice(notice.kind, notice.to, kept[0], run_state.numbers_detail(kept)))
    return unsent, replacements


def _withdraw_stops(connection: sqlite3.Connection, now: str, pressed: set[int]) -> list[Notice]:
    """Give up the owed stop notices that name a row pressed again (sent later, they would stop it). → those notices written again for the other rows."""
    replacements: list[Notice] = []
    for pending in pending_notice_rows.list_open(connection):
        notice = pending.notice
        if notice.kind is not NoticeKind.RUN_STOP:
            continue
        working, queued = run_state.stop_numbers(notice.detail)
        if not pressed & {*working, *queued}:
            continue
        pending_notice_rows.give_up(connection, pending.id, now)
        working, queued = ([number for number in numbers if number not in pressed] for numbers in (working, queued))
        if working or queued:
            replacements.append(Notice(notice.kind, notice.to, (working or queued)[0], run_state.stop_detail(working, queued)))
    return replacements


def claim_starts(database: DeckDatabase, notices: Sequence[Notice]) -> list[Notice]:
    """The notices about to be kept, with what the run adds to them: an `unblocked` or `answered` of a run row that may go on also says to start it (and
    is written down as the telling), and an `unblocked` whose row was already told so since its wait ended is left out."""
    if not any(notice.kind in (NoticeKind.UNBLOCKED, NoticeKind.ANSWERED) for notice in notices):
        return list(notices)
    now = database.now()
    claimed: list[Notice] = []
    with database.transaction() as connection:
        board = _Board(connection)
        for notice in notices:
            item = board.items.get(notice.item_id)
            if (notice.kind not in (NoticeKind.UNBLOCKED, NoticeKind.ANSWERED) or item is None
                    or not run_state.may_go_on(item, board.links, board.items)):
                claimed.append(notice)
            elif notice.kind is NoticeKind.ANSWERED or board.trace(item).told is None:
                board.note(notice.item_id, now, run_state.TOLD)
                claimed.append(run_state.with_start_mark(notice))
    return claimed


def patrol(database: DeckDatabase) -> Patrolled:
    """Look at the run rows that can start and have not: tell the ones nobody told, tell again the ones untaken for `NUDGE_AFTER`, and mark stuck the ones
    still untaken that long after."""
    with database.reading() as connection:
        if not any(item.run_at is not None and item.state in run_state.RUNNABLE_STATES for item in item_rows.list_all(connection)):
            return Patrolled()
    now = database.now()
    moment = parse_time(now)
    to_start: list[Call] = []
    to_nudge: list[Call] = []
    stuck: list[int] = []
    with database.transaction() as connection:
        board = _Board(connection)
        for item_id in sorted(board.shown):
            item = board.items[item_id]
            if moment is None or not run_state.ready(item, board.links, board.items):
                continue
            found = board.trace(item)
            call = Call(item_id, run_state.holder_of(item) or "")
            if found.told is None:
                board.note(item_id, now, run_state.TOLD)
                to_start.append(call)
            elif found.worked:
                continue
            elif found.nudged is None:
                if run_state.is_due(found.told, moment):
                    board.note(item_id, now, run_state.NUDGED)
                    to_nudge.append(call)
            elif found.stuck is None and run_state.is_due(found.nudged, moment):
                board.note(item_id, now, run_state.STUCK)
                stuck.append(item_id)
    return Patrolled(tuple(to_start), tuple(to_nudge), tuple(stuck))


def run_fields(database: DeckDatabase, item_ids: Sequence[int]) -> dict[int, dict[str, Any] | None]:
    """The `run` field (`rules/run_state.py` `run_field`) of each row named, by number."""
    moment: datetime | None = parse_time(database.now())
    if not item_ids or moment is None:
        return {}
    with database.reading() as connection:
        board = _Board(connection)
        seen = seen_lines(event_log.read_review_lines(connection))
        fields: dict[int, dict[str, Any] | None] = {}
        for item_id in item_ids:
            item = board.items.get(item_id)
            if item is None:
                continue
            found = board.trace(item)
            is_stuck = run_state.ready(item, board.links, board.items) and found.stuck is not None and not found.worked
            fields[item_id] = run_state.run_field(item, board.record(item_id), seen, moment, is_stuck=is_stuck)
    return fields
