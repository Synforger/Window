"""What the notice of a guest's entry of work (`logged`) may say where it is sent. The first line of the entry is a word of the book: it is said only to a
tab that may read the book, and it leaves this machine only as the words of an ended wait do (`closed_words_door.py`). The writer's tier is named only to
a reader who may be shown it (`tier_sight.py`). What cannot be judged is not said, and the notice goes without it. Used by `doors/notice_sender.py`.
"""
from __future__ import annotations

import asyncio
import logging

from backend.deck.doors import closed_words_door
from backend.deck.doors.caller import caller_of
from backend.deck.doors.tier_folders import folders_of_tier
from backend.deck.doors.tier_id import is_tier_id
from backend.deck.doors.tier_mask import HIDDEN_TIER
from backend.deck.doors.tier_sight import hidden_tiers, tiers_outside_boundaries
from backend.deck.notice import Notice
from backend.deck.rules.notices import logged_as, logged_of
from backend.deck.vocabulary import NoticeKind

logger = logging.getLogger(__name__)


async def for_tab(book: str, notice: Notice, tab_id: str) -> Notice:
    """`notice` as the tab `tab_id` of this machine may be told it; any other kind as it is."""
    if notice.kind is not NoticeKind.LOGGED:
        return notice
    writer, words = logged_of(notice)
    try:
        if words and not await closed_words_door.may_be_told(book, tab_id):
            words = ""
        if is_tier_id(writer) and await hidden_tiers([writer], caller_of(tab_id), ()):
            writer = HIDDEN_TIER
    except Exception:  # noqa: BLE001 (what cannot be judged is not said: the notice itself is still owed)
        logger.warning("deck notice goes without the words of an entry book=%s item=%s to=%s", book, notice.item_id, tab_id, exc_info=True)
        writer, words = HIDDEN_TIER, ""
    return logged_as(notice, writer, words)


async def for_machine(book: str, notice: Notice, machine: str) -> Notice:
    """`notice` as it may be carried to `machine` (its name here); any other kind as it is. A writer's tier whose folder is not on this machine is one the
    other machine knows of already; one whose folder is here is named only when it lies in no boundary."""
    if notice.kind is not NoticeKind.LOGGED:
        return notice
    writer, words = logged_of(notice)
    if not closed_words_door.leaves_for(book, machine):
        words = ""
    try:
        here = is_tier_id(writer) and await asyncio.to_thread(folders_of_tier, writer) is not None
        if here and writer not in await tiers_outside_boundaries([writer]):
            writer = HIDDEN_TIER
    except Exception:  # noqa: BLE001 (as above)
        logger.warning("deck notice goes without the writer of an entry book=%s item=%s on %s", book, notice.item_id, machine, exc_info=True)
        writer = HIDDEN_TIER
    return logged_as(notice, writer, words)
