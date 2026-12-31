"""Who may be told the words of the rows that were waited for, and reading them when the reader may: a tab of this machine only when it may read the
book, as `tabs deck show` judges it (`book_access.readable_books`), and another machine only for a book that leaves this one (one with no boundary) when
that machine is trusted to call for its tabs, the line `relay/relay_take.py` draws for a read. What cannot be judged or read is not said, and the notice
goes as it would without it. Used by `doors/notice_sender.py`.
"""
from __future__ import annotations

import asyncio
import logging

from backend._common import config as _config
from backend.deck.doors.book_access import readable_books
from backend.deck.doors.caller import caller_of
from backend.deck.notice import Notice
from backend.deck.rules.closed_words import ClosedWords
from backend.deck.rules.notices import waited_by
from backend.deck.service import closed_words_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase

logger = logging.getLogger(__name__)


async def for_tab(book: str, database: DeckDatabase, notice: Notice, tab_id: str) -> list[ClosedWords]:
    """What `notice` may say to the tab `tab_id` of this machine. Nothing either to a tab whose message would be kept: a kept message is typed later
    and is not judged again."""
    from backend.account_hold import hold_mail  # noqa: PLC0415 (the account hold imports the fallback, which sends through the message route)
    if not waited_by(notice)[0]:
        return []
    try:
        if not any(readable.name == book for readable in await readable_books(caller_of(tab_id))):
            return []
        said = await asyncio.to_thread(closed_words_service.read, database, notice)
        return [] if await asyncio.to_thread(hold_mail.must_keep, tab_id) else said
    except Exception:  # noqa: BLE001 (what cannot be judged or read is not said: the notice itself is still owed)
        logger.warning("deck notice goes without the words of the rows it waited for book=%s item=%s to=%s", book, notice.item_id, tab_id, exc_info=True)
        return []


async def for_machine(book: str, database: DeckDatabase, notice: Notice, machine: str) -> list[ClosedWords]:
    """What `notice` may say to a tab of `machine` (its name here)."""
    declaration = read_declarations().find(book)
    peer = _config.AGENT_MESSAGE_PEERS.get(machine)
    if declaration is None or declaration.boundary is not None or peer is None or not peer.get("operator_said", True):
        return []
    try:
        return await asyncio.to_thread(closed_words_service.read, database, notice)
    except Exception:  # noqa: BLE001 (as above)
        logger.warning("deck notice goes without the words of the rows it waited for book=%s item=%s on %s", book, notice.item_id, machine, exc_info=True)
        return []
