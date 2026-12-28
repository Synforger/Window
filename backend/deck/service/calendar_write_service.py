"""The writing of the operator's events into the primary calendar of a book's Google login: read one, add one, change one,
delete one, and the rooms to offer. Used by `backend/routes/deck_operator_calendar.py`.

An event is read before it is changed or deleted: only an ordinary event the calendar organizes, that does not repeat, is
written, and only at the version the screen read. A new event carries the id the screen chose, so that a send repeated
after a lost answer writes the same event again and makes no second one. Who is told of a write is every guest when a
person besides the operator is among them, else no one.

What was written is put into the book at once. A book that cannot take it does not turn a write Google made into a failure.
Nothing an event says is logged here. The calls block, so the caller runs them in a thread. What is refused is a
`WriteRefused`; a request Google did not answer or turned down is a `CalendarFailure`.
"""
from __future__ import annotations

import logging
import uuid
from pathlib import Path

from backend.deck.rules import calendar_rooms, calendar_write_fields
from backend.deck.rules.calendar_write_fields import BadField
from backend.deck.service import calendar_sync_service
from backend.deck.store import calendar_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.google_calendar.calendar_change import CANCELLED_STATUS, CalendarChange
from backend.google_calendar.calendar_failure import CalendarFailure
from backend.google_calendar.event_writer import (DELETED_STATUS, ID_TAKEN_STATUS, NEVER_THERE_STATUS, VERSION_PASSED_STATUS,
                                                  EventWriter)
from backend.google_calendar.write_body import insert_body, patch_body, send_updates_for
from backend.google_calendar.written_event import WrittenEvent, written_event_of

logger = logging.getLogger(__name__)

BAD_EVENT = "calendar_bad_event"
EVENT_GONE = "calendar_event_gone"
EVENT_READ_ONLY = "calendar_event_read_only"
EVENT_CHANGED = "calendar_event_changed"


class WriteRefused(Exception):
    """A write that is not made. `code` is the door's word for it; `params` says what the screen needs beside it."""

    def __init__(self, code: str, **params: object) -> None:
        super().__init__(code)
        self.code = code
        self.params = params


class CalendarWriteService:
    """The events of one book, written with the key file that writes its calendar."""

    def __init__(self, database: DeckDatabase, book: str, key_file: Path, writer: EventWriter) -> None:
        self._database = database
        self._book = book
        self._key_file = key_file
        self._writer = writer

    def load(self, event_id: str) -> dict:
        """The event as Google holds it now."""
        _check_event_id(event_id)
        item = self._writer.load(self._key_file, event_id)
        current = self._live(item)
        if current.calendar_id is not None:
            self._keep(current.change, current.calendar_id)
        return self._view(current)

    def add(self, event_id: str, given: dict) -> dict:
        """Add an event under `event_id`. When the id is taken, this is a send repeated: the event is written over with what
        was sent."""
        try:
            fields = calendar_write_fields.new_event_fields(event_id, given)
        except BadField as fault:
            raise WriteRefused(BAD_EVENT, field=fault.field) from None
        try:
            item = self._writer.add(self._key_file, insert_body(event_id, fields), send_updates=send_updates_for(0))
        except CalendarFailure as failure:
            if failure.status != ID_TAKEN_STATUS:
                raise
            current = self._writable(event_id)
            return self._write_over(current, patch_body(fields, current, event_id))
        return self._written(item)

    def change(self, event_id: str, etag: str, given: dict) -> dict:
        """Change the fields of `given` on the event, when it is still at the version `etag`."""
        _check_event_id(event_id)
        if not etag:
            raise WriteRefused(BAD_EVENT, field="etag")
        try:
            fields = calendar_write_fields.checked_fields(given)
        except BadField as fault:
            raise WriteRefused(BAD_EVENT, field=fault.field) from None
        current = self._writable(event_id)
        self._check_version(current, etag)
        try:
            fields = calendar_write_fields.timed_fields(fields, current.change.start, current.change.end, current.change.all_day)
        except BadField as fault:
            raise WriteRefused(BAD_EVENT, field=fault.field) from None
        return self._write_over(current, patch_body(fields, current, uuid.uuid4().hex))

    def remove(self, event_id: str, etag: str) -> None:
        """Delete the event, when it is still at the version `etag`. One that is gone already is deleted."""
        _check_event_id(event_id)
        if not etag:
            raise WriteRefused(BAD_EVENT, field="etag")
        item = self._writer.load(self._key_file, event_id)
        if item is None or item.get("status") == CANCELLED_STATUS:
            self._keep_gone(event_id)
            return
        current = self._live(item)
        self._check_writable(current)
        self._check_version(current, etag)
        try:
            self._writer.remove(self._key_file, event_id, etag=current.etag, send_updates=send_updates_for(current.guest_count))
        except CalendarFailure as failure:
            if failure.status == VERSION_PASSED_STATUS:
                try:
                    latest = self._writable(event_id)
                except WriteRefused as refused:
                    if refused.code != EVENT_GONE:
                        raise
                else:
                    raise self._changed(latest) from None
            elif failure.status not in (NEVER_THERE_STATUS, DELETED_STATUS):
                raise
        self._keep_gone(event_id)

    def _write_over(self, current: WrittenEvent, body: dict) -> dict:
        """Change `current` by `body`; an empty one says what the event says already, and nothing is sent."""
        if not body:
            return self._view(current)
        try:
            item = self._writer.change(self._key_file, current.change.id, body, etag=current.etag,
                                       send_updates=send_updates_for(current.guest_count))
        except CalendarFailure as failure:
            if failure.status == VERSION_PASSED_STATUS:
                raise self._changed(self._writable(current.change.id)) from None
            if failure.status in (NEVER_THERE_STATUS, DELETED_STATUS):
                raise WriteRefused(EVENT_GONE) from None
            raise
        return self._written(item)

    def _writable(self, event_id: str) -> WrittenEvent:
        """The event as it is now, when it may be written here."""
        item = self._writer.load(self._key_file, event_id)
        if item is not None and item.get("status") == CANCELLED_STATUS:
            # it was in this calendar and is not now: the book lets go of it as the next read would
            self._keep_gone(event_id)
        current = self._live(item)
        self._check_writable(current)
        return current

    def _live(self, item: dict | None) -> WrittenEvent:
        if item is None or item.get("status") == CANCELLED_STATUS:
            raise WriteRefused(EVENT_GONE)
        current = written_event_of(item)
        if current is None:
            raise CalendarFailure("api_bad_answer")
        return current

    def _check_writable(self, current: WrittenEvent) -> None:
        if current.why_not is not None:
            raise WriteRefused(EVENT_READ_ONLY, why_not=current.why_not)

    def _check_version(self, current: WrittenEvent, etag: str) -> None:
        if current.etag != etag:
            raise self._changed(current)

    def _changed(self, current: WrittenEvent) -> WriteRefused:
        """The refusal of a write on a version that has passed, with the event as it is now."""
        if current.calendar_id is not None:
            self._keep(current.change, current.calendar_id)
        return WriteRefused(EVENT_CHANGED, event=self._view(current))

    def _written(self, item: dict) -> dict:
        written = written_event_of(item)
        if written is None:
            raise CalendarFailure("api_bad_answer")
        self._keep(written.change, written.calendar_id)
        return self._view(written)

    def _keep_gone(self, event_id: str) -> None:
        self._keep(CalendarChange(event_id, True, None, "", "", "", False, None), None)

    def _keep(self, change: CalendarChange, calendar_id: str | None) -> None:
        try:
            calendar_sync_service.keep_written(self._database, change, calendar_id)
        except Exception as error:
            # the write at Google stands: the next read of the calendar brings it. Only the kind of the error is written
            logger.warning("deck calendar write: not kept in the book reason=error_%s", type(error).__name__)

    def _view(self, event: WrittenEvent) -> dict:
        change = event.change
        return {
            "id": change.id, "etag": event.etag, "book": self._book, "title": change.title, "start": change.start,
            "end": change.end, "all_day": change.all_day, "location": change.location, "description": change.description,
            "description_has_format": event.description_has_format, "editable": event.why_not is None,
            "why_not": event.why_not, "guest_count": event.guest_count,
            "rooms": [{"email": room.email, "name": room.name, "state": room.state} for room in event.rooms],
            "meeting": {"state": event.meeting_state, "url": change.meeting_url}, "html_link": change.html_link,
        }


def list_rooms(database: DeckDatabase) -> list[dict]:
    """The rooms the events of the book have had, the latest first. Google is not asked."""
    with database.reading() as connection:
        lists = calendar_rows.guest_lists(connection)
    return [{"email": address, "name": name} for address, name in calendar_rooms.rooms_of(lists)]


def _check_event_id(event_id: str) -> None:
    if not calendar_write_fields.is_event_id(event_id):
        raise WriteRefused(EVENT_GONE)
