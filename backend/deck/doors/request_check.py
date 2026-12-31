"""Look for the words a row keeps as asked in the conversation the row came out of, and mark the row with what was found. The conversation is the one its `origin`
links to (`/?ses=<tab>&at=<time>`), no other, up to that time. A tab of this machine is read here; a tab of another machine, or one this machine does not know,
is asked about at that machine (`POST /agent-messages/deck/request-words`, `routes/deck_peer.py`), except for a book inside a boundary, whose words never leave
the machine. A machine that does not answer, or whose version has no such door, leaves the row unmarked for a later look. Used by `routes/deck.py` (a row just
made), `routes/deck_peer.py` and the ten-minute patrol (`loops.py`).
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from backend._common import config as _config
from backend._common.state import sessions_meta
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors.notice_relay import notice_route
from backend.deck.doors.open_books import database_of
from backend.deck.doors.operator_words import timed_utterances
from backend.deck.item import Item
from backend.deck.rules.origin_link import read_conversation_link
from backend.deck.rules.request_words import said_at, said_part
from backend.deck.service import request_words_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase
from backend.jsonl.head_records import head_records
from backend.peers.peer_call import call_peer

logger = logging.getLogger(__name__)

REQUEST_WORDS_PATH = "/agent-messages/deck/request-words"
#: A machine that sleeps must not hold a write or the look up
ASK_TIMEOUT_SEC = 20.0
#: The most rows one look of the patrol marks
ROWS_PER_LOOK = 20


@dataclass(frozen=True, slots=True)
class Looked:
    """What a look could tell: the part of the words the operator said, None when they are not in the conversation, and when they said it (read only
    for a conversation of this machine: the other machine answers with the words alone)."""

    found: str | None
    at: str | None = None


@dataclass
class _Pass:
    """What one look keeps between rows: the utterances of each tab read, and the machines that did not answer."""

    utterances: dict[str, tuple[bool, list[tuple[str, str]]]] = field(default_factory=dict)
    silent: set[str] = field(default_factory=set)


def said_here(tab: str, at: str, text: str, read: _Pass | None = None) -> tuple[bool, str | None]:
    """Whether this machine knows the tab, and the part of `text` the operator said in its conversations no later than `at`."""
    read = read or _Pass()
    if tab not in read.utterances:
        records = head_records(tab)
        read.utterances[tab] = (bool(records) or tab in sessions_meta, [said for record in records for said in timed_utterances(record)])
    known, utterances = read.utterances[tab]
    return known, said_part(text, utterances, until=at)


async def look(item: Item, *, bounded: bool, read: _Pass | None = None) -> Looked | None:
    """Look for the words of `item` (`bounded`: its book is inside a boundary). → None when it cannot be told yet."""
    read = read or _Pass()
    link = read_conversation_link(item.origin)
    if link is None:
        return Looked(None)
    tab, at = link
    text = item.request_text or ""
    machines = _config.AGENT_MESSAGE_PEERS
    if (named := notice_route.remote_tab_of(tab, machines)) is None:
        tab = tab.removeprefix(f"{_config.MACHINE_NAME}:")
        known, found = await asyncio.to_thread(said_here, tab, at, text, read)
        if known:
            return Looked(found, said_at(found, read.utterances[tab][1], until=at) if found else None)
        asked = list(machines.items())
    else:
        machine, tab = named
        asked = [(machine, machines[machine])]
    if bounded:
        return Looked(None)
    unanswered = False
    for machine, peer in asked:
        # a machine that is not trusted with the operator's word is not asked for it
        if not peer.get("operator_said", True):
            continue
        reply = None if machine in read.silent else await call_peer(machine, peer, REQUEST_WORDS_PATH, {"tab": tab, "at": at, "text": text}, timeout=ASK_TIMEOUT_SEC)
        if reply is None or reply.status != 200 or not isinstance(reply.body.get("known"), bool):
            read.silent.add(machine)
            unanswered = True
        elif reply.body["known"]:
            said = reply.body.get("found")
            return Looked(said if isinstance(said, str) and said.strip() else None)
    return None if unanswered else Looked(None)


async def look_at_made(declaration: BookDeclaration, database: DeckDatabase, item: Item) -> bool | None:
    """Look at a row just made and mark it. → whether its words were found, None when it cannot be told yet. A look that fails is logged and left to the patrol:
    the row is made whatever happens here."""
    try:
        looked = await look(item, bounded=declaration.boundary is not None)
        if looked is None:
            return None
        await asyncio.to_thread(request_words_service.mark, database, item.id or 0, looked.found, said_at=looked.at)
        return looked.found is not None
    except Exception:  # noqa: BLE001 (the write it follows has been made and must be answered)
        logger.exception("deck request words not looked at book=%s item=%s", declaration.name, item.id)
        return None


async def look_in_books() -> int:
    """One look of the patrol: mark at most `ROWS_PER_LOOK` rows of the books kept here. → how many it marked. A row that cannot be told yet does not count."""
    read = _Pass()
    marked = 0
    for declaration in read_declarations().books:
        if marked >= ROWS_PER_LOOK or not declaration.database_file.is_file():
            continue
        try:
            database = await asyncio.to_thread(database_of, declaration)
            rows = await asyncio.to_thread(request_words_service.rows_to_look_at, database)
        except Exception:  # noqa: BLE001 (one book that cannot be looked at does not keep the others from it)
            logger.exception("deck request words look failed book=%s", declaration.name)
            continue
        for item in rows:
            if marked >= ROWS_PER_LOOK:
                break
            try:
                if (looked := await look(item, bounded=declaration.boundary is not None, read=read)) is None:
                    continue
                await asyncio.to_thread(request_words_service.mark, database, item.id or 0, looked.found, said_at=looked.at)
                marked += 1
            except Exception:  # noqa: BLE001 (one row that cannot be looked at does not keep the rows after it from it)
                logger.exception("deck request words not looked at book=%s item=%s", declaration.name, item.id)
    return marked
