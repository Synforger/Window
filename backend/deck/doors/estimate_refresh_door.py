"""The day's refresh of the estimates (`service/estimate_hours_service.py`) in every book this machine holds, at a look of the
ten-minute timer; a book another machine keeps is refreshed there. Blocking work runs in a thread. Used by `deck/loops.py`.
"""
from __future__ import annotations

import asyncio

from backend.deck.doors import deck_wake
from backend.deck.doors.open_books import database_of
from backend.deck.service import estimate_hours_service
from backend.deck.store.book_declarations import read_declarations


async def look_in_books() -> int:
    """One look in every declared book that has a file here. → how many rows were written."""
    written = 0
    for declaration in read_declarations().books:
        if not declaration.database_file.is_file():
            continue
        database = await asyncio.to_thread(database_of, declaration)
        count = await asyncio.to_thread(estimate_hours_service.refresh, database)
        if count:
            deck_wake.changed(declaration.name)
        written += count
    return written
