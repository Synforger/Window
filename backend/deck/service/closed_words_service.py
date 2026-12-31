"""Reading, just before a notice of an ended wait is sent, what it says of the rows that were waited for (`rules/closed_words.py`): each closed row
once, as it is now, so that a row opened again since the notice was kept says nothing. Reads only. Used by `doors/closed_words_door.py`.
"""
from __future__ import annotations

from backend.deck.notice import Notice
from backend.deck.rules import closed_words
from backend.deck.rules.closed_words import ClosedWords
from backend.deck.rules.notices import waited_by
from backend.deck.store import event_log, item_rows, link_rows
from backend.deck.store.deck_database import DeckDatabase


def read(database: DeckDatabase, notice: Notice) -> list[ClosedWords]:
    """What `notice` says of the rows that were waited for, empty for a notice of anything else."""
    waiting, released = waited_by(notice)
    if not waiting:
        return []
    with database.reading() as connection:
        links = link_rows.list_all(connection)
        numbers = dict.fromkeys(number for waiting_id in waiting for number in closed_words.waited_for(
            waiting_id, links, event_log.read(connection, waiting_id) if released else (), released=released))
        rows = [row for number in numbers if (row := item_rows.get(connection, number)) is not None]
        said = [closed_words.of_row(row, event_log.read(connection, row.id)) for row in rows]
    return [one for one in said if one is not None]
