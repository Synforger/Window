"""The past of the done rows, split by account once: for a row whose actuals were counted from the records and are held as
assumed parts (the ones of the version before), the records say which accounts and days the work was done on, and the
amounts are shared out as they show, the totals as they were. A row whose records do not say, or with a record that is gone
and a count that no longer comes to the amount the row holds, stays assumed, as does a value written by hand. A row is looked at once; one whose count a machine could not give is looked
at again after the next start. Goes slowly, one row at a time. Used by `deck/loops.py`.
"""
from __future__ import annotations

import asyncio
import logging

from backend.deck.doors import actual_fill, deck_wake
from backend.deck.doors.open_books import database_of
from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.rules.dates import parse_time
from backend.deck.rules.outlook_window import holder_of
from backend.deck.rules.spent_part import ACTUAL_PARTS
from backend.deck.service import read_service, spent_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import EventKind, State

logger = logging.getLogger(__name__)

#: The rest between two rows, so that the count of the past never takes the machine
PAUSE_SEC = 2.0
#: How far from the amount the row holds a count that lacks a record may be and still be taken as whole, as a share of it
SAME_AMOUNT_SHARE = 0.01


async def split_in_books(pause_sec: float = PAUSE_SEC) -> int:
    """Look at every done row not looked at yet, in every declared book that has a file here. → how many were shared out."""
    total = 0
    away: set[str] = set()
    for declaration in read_declarations().books:
        if not declaration.database_file.is_file():
            continue
        database = await asyncio.to_thread(database_of, declaration)
        shared = 0
        for item_id, fields in await asyncio.to_thread(rows_to_split, database):
            shared += await asyncio.to_thread(split_row, database, item_id, fields, away)
            await asyncio.sleep(pause_sec)
        if shared:
            logger.info("deck past split: %d rows of the book %s split by account", shared, declaration.name)
            deck_wake.changed(declaration.name)
        total += shared
    return total


def rows_to_split(database: DeckDatabase) -> list[tuple[int, list[str]]]:
    """The done rows not looked at yet, each with its actual fields that the records filled and that are held as assumed
    parts whose table is settled."""
    looked = read_service.rows_past_split(database)
    parts = read_service.spent_parts_of_all(database)
    found = []
    for item in read_service.list_items(database):
        held = parts.get(item.id or 0, ())
        if item.state is not State.DONE or item.id in looked or any(part.provisional for part in held):
            continue
        assumed = {(part.side, measure) for part in held if part.assumed
                   for measure in ("pct", "hours") if getattr(part, measure) is not None}
        if not assumed:
            continue
        filled = _filled_by_the_count(read_service.events_of(database, item.id))
        fields = [name for name, kept in ACTUAL_PARTS.items() if kept in assumed and name in filled]
        if fields:
            found.append((item.id or 0, fields))
    return found


def split_row(database: DeckDatabase, item_id: int, fields: list[str], away: set[str] | None = None) -> bool:
    """Count the row's stretches again and share its assumed amounts out as they show; `away` is the machines that did not
    answer in this pass. → whether any was."""
    items = read_service.list_items(database)
    by_id = {item.id: item for item in items}
    done_at = parse_time(read_service.done_times_of_all(database).get(item_id))
    spans = actual_fill.spans_of(database, item_id, done_at)
    found = actual_fill.count_by_machine(spans, holder_of(by_id[item_id], by_id), away) if spans and item_id in by_id else []
    if any(counted.blocked for _machine, counted in found):
        return False  # a machine that is away, or no price table: the next start looks again
    sums = {name: sum(counted.values[name] or 0.0 for _machine, counted in found) for name in ACTUAL_PARTS
            if found and all(counted.values[name] is not None for _machine, counted in found)}
    whole = not any(counted.missing for _machine, counted in found)
    fields = [name for name in fields if name in sums and (whole or _is_same_work(name, sums, by_id[item_id]))]
    parts = [part for _machine, counted in found for part in counted.parts or ()]
    return spent_service.split_past(database, item_id, parts, fields)


def _is_same_work(name: str, counted: dict[str, float], item: Item) -> bool:
    """Whether a count that lacks a record still comes to the work the row holds. A % moves with the weight of the window
    though the work is the same, so one that differs is judged by what the weight does not touch: the head's by its hours,
    the children's by having moved as the head's did, where the hours are the same."""
    held = getattr(item, name)
    if _is_same(counted[name], held):
        return True
    if name == "actual_hours" or not item.actual_hours or not _is_same(counted.get("actual_hours"), item.actual_hours):
        return False
    if name == "actual_head_pct":
        return True
    head = counted.get("actual_head_pct")
    return bool(head and item.actual_head_pct and held) and _is_same(counted[name], held * head / item.actual_head_pct)


def _is_same(counted: float | None, held: float | None) -> bool:
    return counted is not None and held is not None and abs(counted - held) <= SAME_AMOUNT_SHARE * held


def _filled_by_the_count(events: list[Event]) -> set[str]:
    """The actual fields whose last write was the count's own (not a hand's)."""
    last: dict[str, bool] = {}
    for event in events:
        if event.kind is EventKind.ACTUAL_CHANGED:
            for name in ACTUAL_PARTS.keys() & event.payload.keys():
                last[name] = event.payload.get("auto") == "cost_record"
    return {name for name, counted in last.items() if counted}
