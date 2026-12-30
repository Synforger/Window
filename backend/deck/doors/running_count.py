"""The count of the rows at work, at every look of the ten-minute timer: what each has used from its taking up to now is
counted the way a done counts it (`actual_fill.count_by_machine`) and takes the place of what was counted before. Nothing
is written to a row or its record, and what a machine that does not answer counted before stays. Only the books this machine
holds are looked at. Reads the conversation records; blocking work runs in a thread. Used by `deck/loops.py`.
"""
from __future__ import annotations

import asyncio
import logging
import time

from backend._common import config as _config
from backend.deck.doors import actual_fill, deck_wake
from backend.deck.doors.open_books import database_of
from backend.deck.rules.dates import parse_time
from backend.deck.rules.outlook_window import holder_of
from backend.deck.service import read_service, spent_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import State

logger = logging.getLogger(__name__)


async def look_in_books() -> int:
    """One count of the rows at work in every declared book that has a file here. → how many rows changed."""
    changed = 0
    away: set[str] = set()
    for declaration in read_declarations().books:
        if not declaration.database_file.is_file():
            continue
        database = await asyncio.to_thread(database_of, declaration)
        started = time.monotonic()
        counted, moved = await asyncio.to_thread(count_book, database, away=away)
        if counted:
            logger.info("deck running count: book %s, %d rows in %.1fs, %d changed", declaration.name, counted,
                        time.monotonic() - started, moved)
        if moved:
            deck_wake.changed(declaration.name)
        changed += moved
    return changed


def count_book(database: DeckDatabase, at: str | None = None, away: set[str] | None = None) -> tuple[int, int]:
    """Count the rows at work of one book up to `at` (now); `away` is the machines that did not answer in this look. → (how many were counted, how many changed)."""
    items = read_service.list_items(database)
    by_id = {item.id: item for item in items}
    now = parse_time(database.stamp(at))
    away = set() if away is None else away
    counted = moved = 0
    for item in items:
        fields = [name for name in actual_fill.ACTUAL_FIELDS if getattr(item, name) is None]
        if item.state is not State.DOING or not fields or item.id is None:
            continue
        spans = actual_fill.spans_of(database, item.id, now)
        if not spans:
            continue
        counted += 1
        changed = False
        for machine, found in actual_fill.count_by_machine(spans, holder_of(item, by_id), away):
            answered = [] if found.blocked else [name for name in fields if found.values[name] is not None]
            if answered and spent_service.recount(database, item.id, machine or _config.MACHINE_NAME, found.parts or [], answered):
                changed = True
        moved += changed
    return counted, moved
