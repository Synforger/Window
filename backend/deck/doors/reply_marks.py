"""Which rows of a book hold an answer the operator has not seen ("a reply came"), and the lines "your turn" shows for the ones of them that have no row there.
Reads only. Used by `doors/book_reader.py` and `doors/your_turn.py`.
"""
from __future__ import annotations

from typing import Any, Collection, Mapping, Sequence

from backend.deck.doors.row_view import row_json
from backend.deck.item import Item
from backend.deck.service import talk_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.talk import Talk


def unseen_replies(database: DeckDatabase) -> dict[int, Talk]:
    """By the number of the row, the newest answer of each row that the operator has not seen."""
    return {talk.item_id: talk for talk in talk_service.list_unseen(database)}


def mark_rows(entries: Sequence[dict[str, Any]], unseen: Mapping[int, Talk]) -> None:
    """Say on the row of each of `entries` whether it holds an unseen answer (`unseen_reply`)."""
    for entry in entries:
        entry["item"]["unseen_reply"] = entry["item"]["id"] in unseen


def reply_lines(book: str, unseen: Mapping[int, Talk], by_id: Mapping[int | None, Item], labels: Mapping[int, Sequence[str]],
                shown: Collection[int]) -> list[dict[str, Any]]:
    """A line `{item, talk, at, writer_id}` for each row with an unseen answer that is not among `shown` (`writer_id` is the tab that answered)."""
    return [{"item": {**row_json(book, by_id[number], labels.get(number, ())), "unseen_reply": True}, "talk": talk.id,
             "at": talk.replied_at or talk.sent_at, "writer_id": talk.tab}
            for number, talk in unseen.items() if number in by_id and number not in shown]
