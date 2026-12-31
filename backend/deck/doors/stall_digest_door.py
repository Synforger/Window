"""The door of the once-a-day digest of what stands still: in every declared book this machine has a file for, the digests of the day are made and kept
(`service/stall_digest_service.py`). The sending is the patrol's, which sends what is owed (`doors/notice_sender.py`): it calls here after its sends, saying what waits for a held tab,
and sends what was made. Called by `loops.py`.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Collection

from backend._common import config as _config
from backend.deck.doors.notice_relay import notice_route
from backend.deck.doors.open_books import database_of
from backend.deck.pending_notice import PendingNotice
from backend.deck.service import stall_digest_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase

logger = logging.getLogger(__name__)


def machine_of(writer: str) -> str | None:
    """The other machine the tab `writer` (as the record names it) is on, None for a tab of this machine."""
    found = notice_route.remote_tab_of(writer, _config.AGENT_MESSAGE_PEERS)
    return found[0] if found is not None else None


async def make_in_books(held: Collection[tuple[str, int]] = (), waiting: Collection[tuple[str, str]] = ()) -> list[tuple[str, DeckDatabase, PendingNotice]]:
    """Make the day's digests of every declared book that has a file here. → the digests kept, as `(book, database, notice)`. `held` names the owed notices that
    wait for a held tab (not told as undelivered) and `waiting` who was owed a digest when the pass began (no second one), each with the path of its database."""
    made: list[tuple[str, DeckDatabase, PendingNotice]] = []
    for declaration in read_declarations().books:
        if not declaration.database_file.is_file():
            continue
        try:
            database = await asyncio.to_thread(database_of, declaration)
            path = str(database.path)
            kept = await asyncio.to_thread(stall_digest_service.make_digests, database, declaration.name, machine_of=machine_of,
                                           held={notice_id for of, notice_id in held if of == path}, waiting={to for of, to in waiting if of == path})
        except Exception:  # noqa: BLE001 (a book that cannot be looked at does not stop the others, nor the sending of what is owed)
            logger.exception("deck digest failed book=%s", declaration.name)
            continue
        if kept:
            logger.info("deck digest book=%s: %d made", declaration.name, len(kept))
        made += [(declaration.name, database, pending) for pending in kept]
    return made
