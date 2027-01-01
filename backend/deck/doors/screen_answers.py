"""The answers the operator wrote on their screen, as words a tab may quote to cancel a row (`tabs deck cancel <id> --operator-quote <the answer>`). An answer given
there is in no conversation, so the readers of the record (`operator_words.py`) do not find it, and a row the operator let go could be closed by no tab.

A quote is found only when it is the whole of an answer (white space not compared): a part of one may say the opposite of it. Only an answer of the tab's own work
counts: to a question the tab asked, or one on a row its tier holds. Used by `routes/deck.py`.
"""
from __future__ import annotations

import sqlite3

from backend.deck.rules.run_state import holder_of
from backend.deck.store import item_rows, question_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import OPERATOR

# Who wrote an answer given on the screen: `operator`, or `operator@<machine>` from the screen of another machine.
_OF_A_MACHINE = f"{OPERATOR}@"


def answered_at(database: DeckDatabase, tab_id: str, tier: str | None, quote: str) -> str | None:
    """When the operator last answered on the screen with exactly `quote`, to a question of the tab `tab_id` or on a row `tier` holds; None when they did not."""
    wanted = _squeezed(quote)
    if not wanted:
        return None
    with database.reading() as connection:
        for question in question_rows.answered(connection):
            by = question.answered_by or ""
            if (by != OPERATOR and not by.startswith(_OF_A_MACHINE)) or _squeezed(question.answer or "") != wanted:
                continue
            if question.asked_by == tab_id or (tier is not None and _holder(connection, question.item_id) == tier):
                return question.answered_at
    return None


def _holder(connection: sqlite3.Connection, item_id: int) -> str | None:
    item = item_rows.get(connection, item_id)
    return holder_of(item) if item is not None else None


def _squeezed(text: str) -> str:
    return " ".join(text.split())
