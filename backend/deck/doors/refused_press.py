"""What a refused press of the operator's on a proposal leaves behind, on the machine that keeps the book: a line in the record of each refused row, and one notice to
the tab that put the proposal forward with the words the screen showed, once for the same refusal until the row or the entry is mended.

The titles of the rows go into the notice only when the tab that takes it (the one that put the proposal forward, or the one that would take it over while that
tab is closed) may read the book; else the rows are said by their numbers. A failure here is logged and
never takes the place of the refusal. Used by `doors/decision_door.py`.
"""
from __future__ import annotations

import asyncio
import functools
import json
import logging
from dataclasses import replace
from pathlib import Path

from backend._common import config as _config
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors import deck_wake, notice_heir, notice_sender
from backend.deck.doors.book_access import readable_books
from backend.deck.doors.caller import caller_of
from backend.deck.notice import NOTE_BREAK, Notice
from backend.deck.refused import Refused
from backend.deck.rules.proposal_rules import one_line
from backend.deck.rules.refused_lines import refused_entries, refused_head, refused_line
from backend.deck.service import refused_press_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import NoticeKind
from backend.deck.writer import Writer

logger = logging.getLogger(__name__)

#: The dictionary of the operator's screen, so that the notice says what the screen said.
SCREEN_WORDS_FILE = Path(__file__).resolve().parents[3] / "frontend" / "src" / "i18n" / "ja.json"


@functools.lru_cache(maxsize=1)
def screen_words() -> dict[str, str]:
    return json.loads(SCREEN_WORDS_FILE.read_text(encoding="utf-8"))


async def _may_read(declaration: BookDeclaration, tab: str) -> bool:
    """Whether the tab `tab` may be told the words of the rows of the book, as `closed_words_door.py` judges it."""
    if notice_sender.is_remote_tab(tab):
        peer = _config.AGENT_MESSAGE_PEERS.get(tab.partition(":")[0])
        return declaration.boundary is None and peer is not None and peer.get("operator_said", True)
    try:
        return any(book.name == declaration.name for book in await readable_books(caller_of(tab)))
    except Exception:  # noqa: BLE001 (what cannot be judged is not said)
        return False


async def _keep(declaration: BookDeclaration, database: DeckDatabase, writer: Writer, proposal_id: int, refused: Refused, *, is_whole: bool) -> bool:
    entries = refused_entries(refused.rows)
    if not entries:
        return False
    words = await asyncio.to_thread(screen_words)
    press = await asyncio.to_thread(refused_press_service.record, database, writer, proposal_id, entries,
                                    line_of=lambda entry, title: refused_line(entry, title, words))
    if press is None:
        return False
    deck_wake.changed(declaration.name)
    if not press.is_new:
        return True
    first_row = press.rows[0][0].item_id
    owed = Notice(NoticeKind.REFUSED, press.proposal.tab, first_row)
    reader = await asyncio.to_thread(notice_heir.tab_in_hand, database, owed) or press.proposal.tab
    has_titles = await _may_read(declaration, reader)
    lines = [refused_line(entry, title if has_titles else "", words) for entry, title in press.rows]
    if is_whole:
        lines.insert(0, refused_head(len(lines), words))
    said = "\n".join(lines)
    label = one_line(press.proposal.summary) or press.proposal.name
    notice_sender.tell(declaration.name, database,
                       [replace(owed, detail=f"{label}{NOTE_BREAK}{said}")])
    return True


async def keep(declaration: BookDeclaration, database: DeckDatabase, writer: Writer, proposal_id: int, refused: Refused, *, is_whole: bool) -> bool:
    """Record the refused press and tell the tab that put the proposal forward (`is_whole`: the press was on the whole proposal, else on one entry).
    → whether that tab has been told of this refusal, now or before; False for a refusal that is about no entry."""
    try:
        return await _keep(declaration, database, writer, proposal_id, refused, is_whole=is_whole)
    except Exception:  # noqa: BLE001 (the operator is answered with the refusal whatever happens here)
        logger.warning("deck: a refused press was not kept or told: book=%s proposal=%s", declaration.name, proposal_id, exc_info=True)
        return False
