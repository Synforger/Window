"""The doors of Deck with which the operator's screen writes a company calendar (`docs/reference/deck.md`): one event read,
added, changed and deleted in the primary calendar of a book's Google login, and the rooms to offer. Under
`/deck/operator`, which the guard closes to the tabs, and answered to this machine and the tailnet's devices as the other
doors of the screen are (`routes/deck_operator.py`). Only a book this machine keeps, with a key to write with, is written.

The log has one line for each request to Google, with its kind and its time and nothing an event says.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, TypeVar

from fastapi import APIRouter, Query, Request

from backend._common.errors import raise_error
from backend._generated.http_endpoints import PatchDeckOperatorCalendarEventsBookEventRequest, PostDeckOperatorCalendarEventsRequest
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors import deck_wake
from backend.deck.doors.open_books import database_of
from backend.deck.service import calendar_write_service
from backend.deck.service.calendar_write_service import (BAD_EVENT, EVENT_CHANGED, EVENT_GONE, EVENT_READ_ONLY,
                                                         CalendarWriteService, WriteRefused)
from backend.deck.store import calendar_keys
from backend.deck.store.book_declarations import read_declarations
from backend.google_calendar.calendar_failure import CalendarFailure
from backend.google_calendar.event_writer import EventWriter
from backend.routes.deck_operator import _from_the_operators_screen

logger = logging.getLogger(__name__)

router = APIRouter()
Result = TypeVar("Result")
#: The writer of every request, so that they share the access tokens it keeps.
_writer = EventWriter()

#: The status and the words of each refusal of a write.
_REFUSALS = {
    BAD_EVENT: (400, "予定の中身が正しくありません"),
    EVENT_GONE: (404, "その予定はもうありません"),
    EVENT_READ_ONLY: (403, "この予定は読むだけです"),
    EVENT_CHANGED: (409, "予定が先に変わっています。新しい中身を確かめてください"),
}
#: Statuses of Google that say nothing against the request: it may work when sent again.
_PASSING_STATUSES = (408, 429)


def _local_book(name: str) -> BookDeclaration:
    """The book named, when this machine keeps it."""
    declared = read_declarations()
    if declared.find_remote(name) is not None:
        raise_error(409, "calendar_not_writable", "この帳面の暦へは、この機械から書けません", book=name)
    book = declared.find(name)
    if book is None:
        raise_error(404, "deck_unknown_book", f"その帳面はありません: {name}", book=name)
    return book


async def _service(request: Request, name: str) -> CalendarWriteService:
    _from_the_operators_screen(request)
    book = _local_book(name)
    key_file = calendar_keys.write_key_file_of(book.name)
    if key_file is None:
        raise_error(409, "calendar_not_writable", "この帳面には暦へ書く鍵がありません", book=name)
    return CalendarWriteService(await asyncio.to_thread(database_of, book), book.name, key_file, _writer)


async def _ask_google(kind: str, work: Callable[[], Result]) -> Result:
    """Run `work` in a thread, answering what is refused and what fails with the door's codes, and log its kind and time."""
    started = time.monotonic()

    def spent_ms() -> int:
        return round((time.monotonic() - started) * 1000)

    try:
        result = await asyncio.to_thread(work)
    except WriteRefused as refused:
        logger.info("deck calendar write: kind=%s refused=%s ms=%d", kind, refused.code, spent_ms())
        status, words = _REFUSALS[refused.code]
        raise_error(status, refused.code, words, **refused.params)
    except CalendarFailure as failure:
        logger.warning("deck calendar write: kind=%s failed reason=%s ms=%d", kind, failure.reason, spent_ms())
        if failure.status is not None and 400 <= failure.status < 500 and failure.status not in _PASSING_STATUSES:
            raise_error(502, "calendar_write_refused", "Google に断られました")
        raise_error(502, "calendar_unreachable", "予定を読み書きできません")
    except Exception as error:
        # the message of an error can hold what Google answered, so its kind alone is written
        logger.warning("deck calendar write: kind=%s failed reason=error_%s ms=%d", kind, type(error).__name__, spent_ms())
        raise_error(502, "calendar_unreachable", "予定を読み書きできません")
    logger.info("deck calendar write: kind=%s done ms=%d", kind, spent_ms())
    return result


async def _write(kind: str, book: str, work: Callable[[], Result]) -> Result:
    """`_ask_google` for a request that writes: the screens are woken once it is made, since the book holds something new."""
    result = await _ask_google(kind, work)
    deck_wake.changed(book)
    return result


@router.get("/deck/operator/calendar/events/{book}/{event}")
async def get_event(request: Request, book: str, event: str) -> dict:
    """One event as Google holds it now."""
    service = await _service(request, book)
    return {"event": await _ask_google("load", lambda: service.load(event))}


@router.post("/deck/operator/calendar/events")
async def post_event(request: Request, body: PostDeckOperatorCalendarEventsRequest) -> dict:
    """Add an event under the id the screen chose; sending it again writes the same event and makes no other."""
    service = await _service(request, body.book)
    given = body.model_dump(exclude_unset=True, exclude={"book", "id"})
    return {"event": await _write("add", body.book, lambda: service.add(body.id, given))}


@router.patch("/deck/operator/calendar/events/{book}/{event}")
async def patch_event(request: Request, book: str, event: str, body: PatchDeckOperatorCalendarEventsBookEventRequest) -> dict:
    """Change the fields sent on the event at the version sent."""
    service = await _service(request, book)
    given = body.model_dump(exclude_unset=True, exclude={"etag"})
    return {"event": await _write("change", book, lambda: service.change(event, body.etag, given))}


@router.delete("/deck/operator/calendar/events/{book}/{event}")
async def delete_event(request: Request, book: str, event: str, etag: str = Query("")) -> dict:
    """Delete the event at the version sent; one that is gone already is answered as deleted."""
    service = await _service(request, book)
    await _write("remove", book, lambda: service.remove(event, etag))
    return {"ok": True}


@router.get("/deck/operator/calendar/rooms")
async def get_rooms(request: Request, book: str) -> dict:
    """The rooms the events of the book have had. Google is not asked."""
    _from_the_operators_screen(request)
    database = await asyncio.to_thread(database_of, _local_book(book))
    return {"rooms": await asyncio.to_thread(calendar_write_service.list_rooms, database)}
