"""Keep the notices a write owes to tabs until they are delivered: keep them (right after the write that named them), list those
still owed (all, or one by its id), mark one delivered, count a refused try, and give up a notice that is older than `MAX_AGE` (a tab that never
comes back is not tried for ever; the line stays, marked), or one that has no tab or tier on this machine to go to (its row says so too, and
`unreached_notices` reads those back). Called by the mouth that sends the messages (the doors
and the patrol in `loops.py`); nothing here sends.
"""
from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Sequence

from backend.deck.item import Item
from backend.deck.notice import Notice
from backend.deck.pending_notice import PendingNotice
from backend.deck.rules import held_rows, run_state
from backend.deck.rules.dates import parse_time
from backend.deck.rules.notice_rules import stale_reason
from backend.deck.rules.request_recheck import giving_line_of
from backend.deck.rules.stall_digest import OWN_WORDS
from backend.deck.store import event_log, item_rows, pending_notice_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import EventKind, Level, NoticeKind, WriterKind
from backend.deck.writer import CHECK_WRITER

# How long a notice is tried: a week is the longest a tab is left alone in a normal run of work.
MAX_AGE = timedelta(days=7)
# The key of the line a row keeps for a notice that had no place to go (its value is the notice's id), and what that line says.
UNREACHED_KEY = "notice_unreached"
UNREACHED_WORDS = "届け先のタブがこの機械に無い"


def keep_notices(database: DeckDatabase, notices: Sequence[Notice], *, at: str | None = None) -> list[PendingNotice]:
    """Keep each notice as owed. → the lines kept, with their ids (nothing for no notice)."""
    if not notices:
        return []
    now = database.stamp(at)
    with database.transaction() as connection:
        return [PendingNotice(pending_notice_rows.add(connection, notice, now), notice, now) for notice in notices]


def owed_notices(database: DeckDatabase) -> list[PendingNotice]:
    """The notices neither delivered nor given up, oldest first."""
    with database.reading() as connection:
        return pending_notice_rows.list_open(connection)


def get_notice(database: DeckDatabase, notice_id: int) -> PendingNotice | None:
    """The kept notice `notice_id` (delivered or not), None when there is none."""
    with database.reading() as connection:
        return pending_notice_rows.get(connection, notice_id)


def still_owed(database: DeckDatabase, notice_id: int) -> PendingNotice | None:
    """The notice `notice_id` as it is now while it is neither delivered nor given up, else None."""
    with database.reading() as connection:
        return pending_notice_rows.get_open(connection, notice_id)


def sent_details(database: DeckDatabase, kind: NoticeKind) -> list[tuple[str, str]]:
    """The (tab, detail) of every notice of `kind` ever kept, whatever became of it."""
    with database.reading() as connection:
        return pending_notice_rows.sent_details(connection, kind)


def mark_delivered(database: DeckDatabase, notice_id: int) -> None:
    """Mark the notice delivered, and write on each row of the run it speaks of that a word about it arrived: the patrol counts its next word from then."""
    now = database.now()
    with database.transaction() as connection:
        pending_notice_rows.mark_delivered(connection, notice_id, now)
        if (pending := pending_notice_rows.get(connection, notice_id)) is not None:
            _write_arrival(connection, now, pending.notice)


def _write_arrival(connection: sqlite3.Connection, now: str, notice: Notice) -> None:
    held = notice.kind is NoticeKind.RUN_BLOCKED
    about = {held_rows.BLOCKER_KEY: notice.item_id} if held else {}
    for item_id in run_state.blocked_numbers(notice.detail) if held else run_state.rows_asked_to_start(notice):
        if item_rows.get(connection, item_id) is not None:
            event_log.append(connection, item_id, now, CHECK_WRITER, EventKind.PATROLLED, {run_state.RUN_KEY: run_state.DELIVERED, **about})


def count_failed_try(database: DeckDatabase, notice_id: int) -> None:
    now = database.now()
    with database.transaction() as connection:
        pending_notice_rows.count_attempt(connection, notice_id, now)


def give_up(database: DeckDatabase, notice_id: int) -> None:
    """Give up one owed notice (the line stays, marked)."""
    now = database.now()
    with database.transaction() as connection:
        pending_notice_rows.give_up(connection, notice_id, now)


def give_up_unreached(database: DeckDatabase, pending: PendingNotice) -> None:
    """Give up one owed notice that no tab or tier of this machine can take, and write that on its row (when the row is still there)."""
    now = database.now()
    with database.transaction() as connection:
        pending_notice_rows.give_up(connection, pending.id, now)
        if item_rows.get(connection, pending.notice.item_id) is not None:
            event_log.append(connection, pending.notice.item_id, now, CHECK_WRITER, EventKind.PATROLLED,
                             {UNREACHED_KEY: pending.id, "why": UNREACHED_WORDS})


def unreached_notices(connection: sqlite3.Connection) -> list[tuple[PendingNotice, str]]:
    """The notices `give_up_unreached` gave up, each with when it did, oldest first."""
    found = ((event, pending_notice_rows.get(connection, event.payload[UNREACHED_KEY]))
             for event in event_log.read_of_kind(connection, EventKind.PATROLLED) if UNREACHED_KEY in event.payload)
    return [(pending, event.at) for event, pending in found if pending is not None]


def unreached_for(database: DeckDatabase, tier_id: str) -> list[tuple[int, NoticeKind]]:
    """The (row, kind) of the notices with no place that the tier `tier_id` is to be shown, each once: about a row it holds or asked for, still
    worth telling and given up within `MAX_AGE`."""
    now = parse_time(database.now())
    with database.reading() as connection:
        recent = [pending.notice for pending, at in unreached_notices(connection) if now - parse_time(at) <= MAX_AGE]
        if not recent:
            return []
        items = {item.id: item for item in item_rows.list_all(connection)}
        found = [(notice.item_id, notice.kind) for notice in recent
                 if notice.kind not in OWN_WORDS and notice.item_id in items and stale_reason(notice, items) is None
                 and tier_id in _tiers_to_show(connection, items[notice.item_id], items)]
    return list(dict.fromkeys(found))


def _tiers_to_show(connection: sqlite3.Connection, item: Item, items: dict[int | None, Item]) -> set[str]:
    """The tiers that hold the row (its assignee, its owner, the owner of the project it is under) and the one that made it or last gave it."""
    above = items.get(item.parent_id)
    tiers = [item.assignee, item.owner, above.owner if above is not None and above.level is Level.PROJECT else None]
    line = giving_line_of(event_log.read(connection, item.id))
    if line is not None and line.writer_kind is not WriterKind.HUMAN:
        tiers.append(str(line.payload.get("by_tier") or item.owner or ""))
    return {tier for tier in tiers if tier}


def readdress(database: DeckDatabase, notice_id: int, to: str) -> None:
    """Owe the notice `notice_id` to `to` from now on (the machine that takes it asks back whom it is owed to)."""
    with database.transaction() as connection:
        pending_notice_rows.readdress(connection, notice_id, to)


def give_up_old(database: DeckDatabase) -> list[PendingNotice]:
    """Give up the notices kept for longer than `MAX_AGE`. → the ones given up."""
    now = database.now()
    limit = parse_time(now)
    if limit is None:
        return []
    old = [pending for pending in owed_notices(database)
           if (kept := parse_time(pending.created_at)) is not None and limit - kept > MAX_AGE]
    if old:
        with database.transaction() as connection:
            for pending in old:
                pending_notice_rows.give_up(connection, pending.id, now)
    return old
