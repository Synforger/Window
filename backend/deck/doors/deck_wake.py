"""Wake the screens when a book changes. A screen's connection holds an event from `subscribe` and builds the Deck picture again
when it is set (`routes/unified_stream.py`, the `deck` channel); every write that went through the backend calls `changed`
with the book, which moves the book's revision and sets the events, from whatever thread wrote it. The revisions are in
memory: a restart begins them again, and a screen that connects reads the whole picture anyway. Called by `routes/deck.py` and
`routes/deck_operator.py`.
"""
from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager

_events: set[asyncio.Event] = set()
_loop: asyncio.AbstractEventLoop | None = None
_revisions: dict[str, int] = {}


def subscribe() -> asyncio.Event:
    """A new event that `changed` sets. Called in the event loop (the loop `changed` hands to is the one it was called in)."""
    global _loop
    _loop = asyncio.get_running_loop()
    event = asyncio.Event()
    _events.add(event)
    return event


def unsubscribe(event: asyncio.Event) -> None:
    _events.discard(event)


def revisions() -> dict[str, int]:
    """The revision of each book that was written since the backend started."""
    return dict(_revisions)


def forget_all() -> None:
    """Forget the revisions (between tests)."""
    _revisions.clear()


def changed(book: str) -> None:
    """A write went into `book`: its revision moves and every subscribed event is set. Safe from any thread."""
    _move(book)
    _wake()


@contextmanager
def changed_around(book: str) -> Iterator[None]:
    """`changed` for a door that still puts its answer together once its write into `book` went through: the revision moves at once, so
    that what the answer composes is used again (`kept_picture.py`), and the screens are woken when the answer is ready, also when it
    fails. The screen that wrote drops a read it asked for before the answer came, so an earlier wake would cost it a second one."""
    _move(book)
    try:
        yield
    finally:
        _wake()


def _move(book: str) -> None:
    _revisions[book] = _revisions.get(book, 0) + 1


def _wake() -> None:
    loop = _loop
    if loop is None or not _events:
        return
    try:
        loop.call_soon_threadsafe(_set_all)
    except RuntimeError:
        # the loop is closed (the backend is stopping): there is no screen left to wake
        return


def _set_all() -> None:
    for event in list(_events):
        event.set()
