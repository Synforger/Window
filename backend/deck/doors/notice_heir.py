"""Who takes a notice of what the operator settled (`rules/notice_rules.py` `RESULT_KINDS`) when the tab that asked is closed: the tab of the same tier,
one placed for it when the tier has none, else the tab the way to the conversation of a row would give (`tier_holder.py`). Once it is delivered, the row
that named the closed tab names the one that took over. The sender (`notice_sender.py`) asks here; nothing else picks.
"""
from __future__ import annotations

import asyncio
import logging

from backend._common import config as _config
from backend._common.state import sessions_meta
from backend.deck.doors import notice_sender
from backend.deck.doors.notice_relay import notice_route
from backend.deck.doors.row_places import tiers_holding
from backend.deck.doors.tier_holder import holder_tab, named_tab
from backend.deck.doors.tier_id import is_tier_id
from backend.deck.notice import Notice
from backend.deck.pending_notice import PendingNotice
from backend.deck.rules.notice_rules import RESULT_KINDS
from backend.deck.service import counterpart_service, read_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase

logger = logging.getLogger(__name__)

# How the id of a tab starts: what tells a closed tab from a tier or a person's name.
_TAB_PREFIX = "ses_"


def _tier_in(address: str) -> str | None:
    """The tier id `address` names, without the other machine's name; None when it names no tier."""
    named = notice_route.remote_tier_of(address, _config.AGENT_MESSAGE_PEERS)
    tier = named[1] if named is not None else address
    return tier if is_tier_id(tier) else None


def is_closed_tab(to: str) -> bool:
    """Whether `to` is a tab of this machine that is not there any more."""
    return to.startswith(_TAB_PREFIX) and to not in sessions_meta


def _tier_of_tab(database: DeckDatabase, tab_id: str, item_id: int) -> str | None:
    """The tier of a tab, from what it wrote: on the row first, then anywhere in the book."""
    for row in (item_id, None):
        if (tier := notice_sender.tier_of_writer(read_service.events_of(database, row), tab_id)) is not None:
            return tier
    return None


def asking_tier(database: DeckDatabase, to: str, item_id: int) -> str | None:
    """The tier of who is to be told: the tier `to` names, else the tier of the tab `to`, else the first tier that holds the row."""
    if (tier := _tier_in(to) or _tier_of_tab(database, to, item_id)) is not None:
        return tier
    item = read_service.get_item(database, item_id)
    holding = tiers_holding(database, item) if item is not None else []
    return holding[0] if holding else None


def tab_in_hand(database: DeckDatabase, notice: Notice) -> str | None:
    """The open tab that would take over `notice` now, nothing placed: what a write asks to leave itself untold."""
    if notice.kind not in RESULT_KINDS or not is_closed_tab(notice.to):
        return None
    tier = asking_tier(database, notice.to, notice.item_id)
    return notice_sender.tab_for(tier) if tier is not None else None


async def heir_tab(book: str, database: DeckDatabase, pending: PendingNotice) -> str | None:
    """The tab of this machine that takes over `pending`, placed when the tier has none; None when this machine can give it to nobody (it stays owed)."""
    notice = pending.notice
    declaration = read_declarations().find(book)
    if declaration is None or not (is_closed_tab(notice.to) or _tier_in(notice.to) is not None):
        return None
    tier = await asyncio.to_thread(asking_tier, database, notice.to, notice.item_id)
    try:
        if tier is not None and (tab := await named_tab([tier], declaration, may_place=True)) is not None:
            return tab
        item = await asyncio.to_thread(read_service.get_item, database, notice.item_id)
        holding = await asyncio.to_thread(tiers_holding, database, item) if item is not None else []
        return await holder_tab([*([tier] if tier is not None else []), *holding], declaration, item=notice.item_id)
    except Exception:  # noqa: BLE001 (the notice stays owed and the patrol tries again)
        logger.warning("deck notice: no tab could take over book=%s notice=%s", book, pending.id, exc_info=True)
        return None


def hand_over(database: DeckDatabase, pending: PendingNotice, heir: str) -> None:
    """After `pending` reached `heir` (a tab, or `<machine>:<tab id>`): a row that names the tab that is gone names `heir` from now on. A row that names
    another open tab keeps it."""
    notice = pending.notice
    if notice.kind not in RESULT_KINDS:
        return
    item = read_service.get_item(database, notice.item_id)
    gone = item.counterpart_tab if item is not None else None
    if not gone or gone == heir or gone in sessions_meta:
        return
    if gone != notice.to:  # the notice was already owed to the tier: only a tab of that tier is the one it took over from
        tier = _tier_in(notice.to)
        if tier is None or asking_tier(database, gone, notice.item_id) != tier:
            return
    counterpart_service.hand_over(database, notice.item_id, gone, heir)
