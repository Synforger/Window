"""The door of the watch for a stall, on the ten-minute timer: the rows of the books this machine holds, read as the screen reads them, are looked at for
an expected end of "Running" that moved half a day later, and the command of the setting is run for the pull requests green for an hour
(`rules/slip_watch.py`). Each finding is kept as one notice of the kind `slipping` to the tier of the setting and sent (`notice_sender.py`, which sends
again what did not arrive). Nothing is read or run without the setting `deck_slip_watch`, and nothing is written on a row. Called by `loops.py`.
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Sequence

from backend._common import config as _config
from backend._internal.check_process import run_check_process
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors import book_reader, notice_sender, run_door
from backend.deck.doors.open_books import database_of
from backend.deck.doors.row_view import link_json
from backend.deck.rules import slip_watch, slip_watch_text
from backend.deck.rules.finish_time import PACE
from backend.deck.rules.notices import slipping_notice
from backend.deck.service import read_service
from backend.deck.store import slip_watch_store
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase

logger = logging.getLogger(__name__)

# How long the command that lists the pull requests may take.
PULLS_TIMEOUT_SEC = 20.0

_Books = Sequence[tuple[BookDeclaration, DeckDatabase]]


async def look_in_books(now: datetime | None = None) -> int:
    """One look of both watches in every declared book that has a file here. → how many notices were kept to be sent."""
    watch = _config.DECK_SLIP_WATCH
    if watch is None:
        return 0
    books = [(declaration, await asyncio.to_thread(database_of, declaration))
             for declaration in read_declarations().books if declaration.database_file.is_file()]
    now = now or datetime.now(timezone.utc)
    told = 0
    try:
        told += await _look_at_finish(watch.tier, books, now)
    except Exception:  # noqa: BLE001 (one watch that cannot look does not stop the other)
        logger.exception("deck slip watch: the look at the expected end failed")
    if watch.pulls_command:
        told += await _look_at_pulls(watch.tier, watch.pulls_command, books, now)
    return told


async def _look_at_finish(tier: str, books: _Books, now: datetime) -> int:
    pictures = await asyncio.to_thread(_pictures_of, books)
    kept = await asyncio.to_thread(slip_watch_store.load)
    memory, slip = slip_watch.look_at_finish(pictures, now.timestamp() * 1000, kept.finish)
    told = 0
    if slip is not None:
        told = _tell(tier, books, slip_watch_text.slip_words(slip), None if slip.leading == PACE else slip.leading)
        if not told:
            return 0
    # saved after the notice is kept: a notice that could not be kept is judged again at the next look
    await asyncio.to_thread(slip_watch_store.save, replace(kept, finish=memory))
    return told


async def _look_at_pulls(tier: str, command: list[str], books: _Books, now: datetime) -> int:
    pulls = await _listed_pulls(command)
    if pulls is None:
        return 0
    kept = await asyncio.to_thread(slip_watch_store.load)
    told_keys, due = slip_watch.look_at_pulls(pulls, now, kept.pulls)
    told = 0
    if due:
        told = _tell(tier, books, slip_watch_text.pulls_words(due, now), None)
        if not told:
            return 0
    await asyncio.to_thread(slip_watch_store.save, replace(kept, pulls=tuple(told_keys)))
    return told


async def _listed_pulls(command: list[str]) -> list[slip_watch.Pull] | None:
    """What the command lists, None when it did not say. What it printed is never logged."""
    try:
        ran = await run_check_process(command, PULLS_TIMEOUT_SEC)
    except (OSError, subprocess.TimeoutExpired) as failed:
        logger.warning("deck slip watch: the command of the pull requests did not run: %s", type(failed).__name__)
        return None
    if ran.returncode != 0:
        logger.warning("deck slip watch: the command of the pull requests ended with %d", ran.returncode)
        return None
    pulls = slip_watch.parse_pulls(ran.stdout)
    if pulls is None:
        logger.warning("deck slip watch: the command of the pull requests printed something else than the list it is to print")
    return pulls


def _pictures_of(books: _Books) -> list[dict[str, Any]]:
    return [{"name": declaration.name, "items": run_door.with_runs(database, book_reader.kept_rows(database, declaration.name)),
             "links": [link_json(link) for link in read_service.list_links(database)]} for declaration, database in books]


def _tell(tier: str, books: _Books, words: str, row: str | None) -> int:
    """Keep and send one notice: about the row `row` (`<book>:<id>`), or about none. → 1, or 0 when no book has a row to keep it on."""
    if row is not None:
        book, _, number = row.rpartition(":")
        database = next(database for declaration, database in books if declaration.name == book)
        notice_sender.tell(book, database, [slipping_notice(tier, int(number), words, about_row=True)])
        return 1
    # a book with no boundary first: its notice may also go to a tab of the other machine
    for declaration, database in sorted(books, key=lambda one: one[0].boundary is not None):
        if items := read_service.list_items(database):
            held = next((item for item in items if item.permanent_key is None), items[0])
            notice_sender.tell(declaration.name, database, [slipping_notice(tier, held.id or 0, words, about_row=False)])
            return 1
    logger.warning("deck slip watch: no book has a row to keep the notice on")
    return 0
