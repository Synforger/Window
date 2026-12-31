"""What a door composed of a book, used again while the book stays as it is: no write into it (`store/deck_database.py:kept_of`), no
change told to the screens (`doors/deck_wake.py`), and the same hour of the same day, since what is shown moves with the time. Only
what the book and the time decide is composed here; what also depends on something outside them (the tabs that run, the table of
accounts) the door puts in each time. What is handed out is shared by the calls, so a caller reads it and changes a copy.
Calls that find nothing to use at the same time make it once: one composes and the others wait for it. So a caller does not
hold the book (`database.reading()`) around the call. Used by `doors/book_reader.py`, `doors/book_picture.py` and `doors/your_turn.py`.
"""
from __future__ import annotations

import threading
import weakref
from typing import Any, Callable, TypeVar

from backend.deck.doors import deck_wake
from backend.deck.store.deck_database import DeckDatabase, kept_of

Picture = TypeVar("Picture")
#: How much of the time of a write (`2026-12-31T05`) a picture is good for.
_HOUR_LENGTH = len("YYYY-MM-DDTHH")


#: For each open book, the lock under which each of its pictures is composed, by the name of the picture.
_composing: weakref.WeakKeyDictionary[DeckDatabase, dict[str, threading.Lock]] = weakref.WeakKeyDictionary()
_composing_guard = threading.Lock()


def kept_picture(book: str, database: DeckDatabase, name: str, compose: Callable[[], Picture]) -> Picture:
    """What `compose` made of the book `book` under `name`, made again once the book or the hour has moved."""
    kept, moment = _look(book, database)
    if kept is None:
        return compose()
    found = kept.get(("picture", name))
    if found is not None and found[0] == moment:
        return found[1]
    with _composing_lock(database, name):
        # looked at again: the one waited for may have made it, or the book may have moved since it began
        kept, moment = _look(book, database)
        if kept is None:
            return compose()
        found = kept.get(("picture", name))
        if found is None or found[0] != moment:
            # composed with the book free: a write in between empties `kept`, so what lands in it here is not used again
            found = kept[("picture", name)] = (moment, compose())
        return found[1]


def _look(book: str, database: DeckDatabase) -> tuple[dict[Any, Any] | None, tuple[int, object, str]]:
    """Where the pictures of the book as it is now are kept (None where nothing is), and the moment a picture made now is of."""
    with database.reading() as connection:
        kept = kept_of(connection)
    return kept, (deck_wake.revisions().get(book, 0), database.today(), database.now()[:_HOUR_LENGTH])


def _composing_lock(database: DeckDatabase, name: str) -> threading.Lock:
    with _composing_guard:
        return _composing.setdefault(database, {}).setdefault(name, threading.Lock())
