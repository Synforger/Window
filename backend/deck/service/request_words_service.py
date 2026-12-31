"""The rows whose words of a request have not been looked for in the conversation they came out of, and the mark that keeps what a look found: one line of the
record, Deck's own (`approval_line.REQUEST_WORDS_KEY`: the part the operator said, or null, with when they said it if that was read). A row is marked once. Reads and writes the book; the look itself
is `doors/request_check.py`.
"""
from __future__ import annotations

from backend.deck.item import Item
from backend.deck.rules.approval_line import REQUEST_WORDS_AT_KEY, REQUEST_WORDS_KEY, was_asked_by_operator
from backend.deck.rules.required_fields import is_blank
from backend.deck.store import event_log, item_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import CLOSED_STATES, EventKind, Level
from backend.deck.writer import CHECK_WRITER


def rows_to_look_at(database: DeckDatabase) -> list[Item]:
    """The open tasks that keep the words of a request, carry no mark yet and are not known to be asked for by the operator, by number."""
    with database.reading() as connection:
        found: list[Item] = []
        for item in item_rows.list_all(connection):
            if item.level is not Level.TASK or item.state in CLOSED_STATES or is_blank(item.request_text):
                continue
            events = event_log.read(connection, item.id)
            if not was_asked_by_operator(events) and not any(REQUEST_WORDS_KEY in event.payload for event in events):
                found.append(item)
        return found


def mark(database: DeckDatabase, item_id: int, found: str | None, *, said_at: str | None = None) -> None:
    """Keep on the row what a look found, unless it carries a mark already."""
    now = database.now()
    with database.transaction() as connection:
        if not any(REQUEST_WORDS_KEY in event.payload for event in event_log.read(connection, item_id)):
            when = {REQUEST_WORDS_AT_KEY: said_at} if found and said_at else {}
            event_log.append(connection, item_id, now, CHECK_WRITER, EventKind.PATROLLED, {REQUEST_WORDS_KEY: found, **when})
