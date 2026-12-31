"""Keeping and ending the talks of the rows of one book. A talk changes no row and writes no line of the record: it is the operator's screen's own.
Used by the doors of the talks (`doors/talk_sending.py`, `doors/talk_outbox.py`, `doors/talk_replies.py`) and by `doors/your_turn.py`.
"""
from __future__ import annotations

from typing import Sequence

from backend.deck.rules.dates import parse_time
from backend.deck.store import talk_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.talk import UNSENT_STATES, Talk, TalkState, TalkVia


def keep(database: DeckDatabase, item_id: int, words: str, via: TalkVia, tab: str, tab_name: str = "", state: TalkState = TalkState.WAITING) -> int:
    with database.transaction() as connection:
        return talk_rows.add(connection, item_id, words, database.now(), via, tab, tab_name, state)


def place(database: DeckDatabase, talk_id: int, tab: str, tab_name: str) -> None:
    """Say which tab the words of a talk went to."""
    with database.transaction() as connection:
        talk_rows.set_tab(connection, talk_id, tab, tab_name)


def finish(database: DeckDatabase, talk_id: int, state: TalkState, reply: str | None = None, *, is_arrival_known: bool = False) -> bool:
    """End a talk with the outcome of its tab. Words that are not known to have arrived are ended only by an outcome that shows they did: an
    answer, or `is_arrival_known`; any other end would take them from the operator's sight."""
    ended = (TalkState.SENDING, TalkState.WAITING)
    if state is TalkState.ANSWERED or is_arrival_known:
        ended = (*ended, TalkState.UNSURE)
    with database.transaction() as connection:
        return talk_rows.finish(connection, talk_id, state, reply, database.now(), ended)


def arrive(database: DeckDatabase, talk_id: int, reason: str = "") -> bool:
    with database.transaction() as connection:
        return talk_rows.arrive(connection, talk_id, reason)


def miss(database: DeckDatabase, talk_id: int, state: TalkState, reason: str) -> bool:
    with database.transaction() as connection:
        return talk_rows.miss(connection, talk_id, state, reason)


def send_again(database: DeckDatabase, talk_id: int, tab: str, tab_name: str) -> bool:
    with database.transaction() as connection:
        return talk_rows.send_again(connection, talk_id, database.now(), tab, tab_name)


def list_sending(database: DeckDatabase) -> list[Talk]:
    with database.reading() as connection:
        return talk_rows.list_in_states(connection, (TalkState.SENDING,))


def list_unsent(database: DeckDatabase) -> list[Talk]:
    """The talks of every row whose words are not known to be in a tab, the oldest first."""
    with database.reading() as connection:
        return talk_rows.list_in_states(connection, UNSENT_STATES)


def list_unseen(database: DeckDatabase) -> list[Talk]:
    """The answers of every row that the operator has not seen, the oldest first."""
    with database.reading() as connection:
        return talk_rows.list_unseen(connection)


def see(database: DeckDatabase, item_id: int, talk_ids: Sequence[int]) -> int:
    """Say that the operator saw those answers of a row. → how many were not seen before (0 writes nothing)."""
    if not talk_ids:
        return 0
    with database.transaction() as connection:
        return talk_rows.mark_seen(connection, item_id, talk_ids, database.now())


def discard(database: DeckDatabase, item_id: int, talk_id: int) -> bool:
    """Delete words of a row that are not known to be in a tab, unsent. → whether they were deleted now."""
    with database.transaction() as connection:
        return talk_rows.delete_unsent(connection, item_id, talk_id)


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
