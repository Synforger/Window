"""One event of the primary calendar of a key's owner: read it, add it, change it, delete it. Used by
`backend/deck/service/calendar_write_service.py`.

An insert and a change are sent with `conferenceDataVersion=1` and `supportsAttachments=true`, without which Google drops the video
meeting or the attachments the event already has. A change is a PATCH (only the fields sent are changed, an array is
replaced whole, a field sent as null is cleared). A change and a deletion carry `If-Match`, so that Google refuses them
(412) when the event has another version by now. An insert takes no such condition; it carries the event's own id, so
that sending it twice makes one event (409 the second time). Who is told of a write (`sendUpdates`) is the caller's choice.
The documents: https://developers.google.com/workspace/calendar/api/v3/reference/events ,
https://developers.google.com/workspace/calendar/api/guides/version-resources (If-Match) and
https://developers.google.com/workspace/calendar/api/guides/performance (PATCH, its arrays, nulls and If-Match)

The calls block, so the caller runs them in a thread. A failure is a `CalendarFailure` that names its kind only.
"""
from __future__ import annotations

import urllib.parse
from pathlib import Path

from backend.google_calendar import google_transport
from backend.google_calendar.access_tokens import AccessTokens
from backend.google_calendar.calendar_change import CANCELLED_STATUS
from backend.google_calendar.calendar_failure import CalendarFailure

EVENTS_PATH = "/calendars/primary/events"
#: What an insert and a change ask Google to keep of an event (a deletion takes neither).
WRITE_QUERY = {"conferenceDataVersion": "1", "supportsAttachments": "true"}
#: Google's answer for an event the calendar never had, and for one it had and deleted.
NEVER_THERE_STATUS = 404
DELETED_STATUS = 410
#: Google's answer to an insert whose id is taken, and to a change whose `If-Match` no longer holds.
ID_TAKEN_STATUS = 409
VERSION_PASSED_STATUS = 412


class EventWriter:
    """The primary calendar of the owners of the key files it is asked with."""

    def __init__(self, tokens: AccessTokens | None = None) -> None:
        self._tokens = tokens or AccessTokens()

    def load(self, credentials_file: Path, event_id: str) -> dict | None:
        """The event as Google holds it now; None when the calendar has no such event. A deleted one is answered with
        `status` `cancelled`. Raises `CalendarFailure`."""
        try:
            return self._send(credentials_file, "GET", _event_path(event_id), {})
        except CalendarFailure as failure:
            if failure.status == NEVER_THERE_STATUS:
                return None
            if failure.status == DELETED_STATUS:
                return {"id": event_id, "status": CANCELLED_STATUS}
            raise

    def add(self, credentials_file: Path, body: dict, *, send_updates: str) -> dict:
        """Add the event of `body` (which names its own id) and answer it as Google keeps it. Raises `CalendarFailure`,
        with the status `ID_TAKEN_STATUS` when the id is taken."""
        return self._send(credentials_file, "POST", EVENTS_PATH, {**WRITE_QUERY, "sendUpdates": send_updates}, body=body)

    def change(self, credentials_file: Path, event_id: str, body: dict, *, etag: str, send_updates: str) -> dict:
        """Change the fields of `body` on the event whose version is `etag` and answer it as Google keeps it. Raises
        `CalendarFailure`, with the status `VERSION_PASSED_STATUS` when the event has another version."""
        return self._send(credentials_file, "PATCH", _event_path(event_id), {**WRITE_QUERY, "sendUpdates": send_updates},
                          body=body, if_match=etag)

    def remove(self, credentials_file: Path, event_id: str, *, etag: str, send_updates: str) -> None:
        """Delete the event whose version is `etag`. Raises `CalendarFailure`, as `change` does."""
        self._send(credentials_file, "DELETE", _event_path(event_id), {"sendUpdates": send_updates}, if_match=etag)

    def _send(self, credentials_file: Path, method: str, path: str, query: dict[str, str], *, body: dict | None = None,
              if_match: str | None = None) -> dict:
        try:
            return google_transport.send_json(method, path, query, self._tokens.load(credentials_file), body=body,
                                              if_match=if_match)
        except CalendarFailure as failure:
            if failure.status != 401:
                raise
        # a token Google took back before its end (nothing was done): one new token, one more try
        self._tokens.remove(credentials_file)
        return google_transport.send_json(method, path, query, self._tokens.load(credentials_file), body=body,
                                          if_match=if_match)


def _event_path(event_id: str) -> str:
    return f"{EVENTS_PATH}/{urllib.parse.quote(event_id, safe='')}"
