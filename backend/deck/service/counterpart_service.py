"""Move the tab a row names as the one to talk with (`counterpart_tab`) to the tab that took over from it, and say so in the record of the row as
Deck's own line (it is no change the operator is to look at). Used by `doors/notice_heir.py`.
"""
from __future__ import annotations

from backend.deck.store import event_log, item_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import EventKind
from backend.deck.writer import CHECK_WRITER

#: The key of the line of the record that says which tab took over from which.
HANDED_KEY = "counterpart_handed"


def hand_over(database: DeckDatabase, item_id: int, gone: str, heir: str) -> bool:
    """Write `heir` where the row `item_id` still names `gone`. → whether it did (the row is read again inside the write)."""
    now = database.stamp(None)
    with database.transaction() as connection:
        item = item_rows.get(connection, item_id)
        if item is None or item.counterpart_tab != gone:
            return False
        item_rows.replace(connection, item.with_changes(counterpart_tab=heir, updated_at=now))
        event_log.append(connection, item_id, now, CHECK_WRITER, EventKind.PATROLLED, {HANDED_KEY: {"from": gone, "to": heir}})
    return True
