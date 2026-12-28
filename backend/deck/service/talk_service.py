"""Keeping and ending the talks of the rows of one book. A talk changes no row and writes no line of the record: it is the operator's screen's own.
Used by the doors of the talks (`doors/talk_sending.py`, `doors/talk_replies.py`).
"""
from __future__ import annotations

from backend.deck.rules.dates import parse_time
from backend.deck.store import talk_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.talk import Talk, TalkState, TalkVia


def keep(database: DeckDatabase, item_id: int, words: str, via: TalkVia, tab: str, tab_name: str = "") -> int:
    with database.transaction() as connection:
        return talk_rows.add(connection, item_id, words, database.now(), via, tab, tab_name)


def place(database: DeckDatabase, talk_id: int, tab: str, tab_name: str) -> None:
    """Say which tab the words of a talk went to."""
    with database.transaction() as connection:
        talk_rows.set_tab(connection, talk_id, tab, tab_name)


def finish(database: DeckDatabase, talk_id: int, state: TalkState, reply: str | None = None) -> bool:
    with database.transaction() as connection:
        return talk_rows.finish(connection, talk_id, state, reply, database.now())


def drop(database: DeckDatabase, talk_id: int) -> None:
    """Take back a talk whose words were not sent."""
    with database.transaction() as connection:
        talk_rows.delete(connection, talk_id)


def expire(database: DeckDatabase, item_id: int, kept_sec: float) -> None:
    """End as answered elsewhere the talks of a row that have waited longer than `kept_sec`: the machine that was to hand their answer over has
    lost its wait."""
    now = database.now()
    for talk in list_of(database, item_id):
        sent, moment = parse_time(talk.sent_at), parse_time(now)
        if talk.state is TalkState.WAITING and sent is not None and moment is not None and (moment - sent).total_seconds() > kept_sec:
            finish(database, talk.id, TalkState.ELSEWHERE)


def get(database: DeckDatabase, talk_id: int) -> Talk | None:
    with database.reading() as connection:
        return talk_rows.get(connection, talk_id)


def list_of(database: DeckDatabase, item_id: int) -> list[Talk]:
    with database.reading() as connection:
        return talk_rows.list_of_item(connection, item_id)
