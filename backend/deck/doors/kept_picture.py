"""What a door composed of a book, used again while the book stays as it is: no write into it (`store/deck_database.py:kept_of`), no
change told to the screens (`doors/deck_wake.py`), and the same hour of the same day, since what is shown moves with the time. Only
what the book and the time decide is composed here; what also depends on something outside them (the tabs that run, the table of
accounts) the door puts in each time. What is handed out is shared by the calls, so a caller reads it and changes a copy.
Used by `doors/book_picture.py` and `doors/your_turn.py`.
"""
from __future__ import annotations

from typing import Callable, TypeVar

from backend.deck.doors import deck_wake
from backend.deck.store.deck_database import DeckDatabase, kept_of

Picture = TypeVar("Picture")
#: How much of the time of a write (`2026-12-31T05`) a picture is good for.
_HOUR_LENGTH = len("YYYY-MM-DDTHH")


def kept_picture(book: str, database: DeckDatabase, name: str, compose: Callable[[], Picture]) -> Picture:
    """What `compose` made of the book `book` under `name`, made again once the book or the hour has moved."""
    with database.reading() as connection:
        kept = kept_of(connection)
    if kept is None:
        return compose()
    moment = (deck_wake.revisions().get(book, 0), database.today(), database.now()[:_HOUR_LENGTH])
    found = kept.get(("picture", name))
    if found is None or found[0] != moment:
        # composed with the book free: a write in between empties `kept`, so what lands in it here is not used again
        found = kept[("picture", name)] = (moment, compose())
    return found[1]
