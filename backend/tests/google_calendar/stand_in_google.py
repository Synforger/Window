"""A Google that stands in on this machine: the token's door and the calendar API's list of calendars and their events, and
the writing of one event into the primary calendar (insert, read, delete) with a room that answers as a script says.
`StandInPrimaryCalendar` keeps the events of the primary calendar as Google does (ids, versions, `If-Match`, PATCH, the
room and the meeting that are settled later), for the tests of what Deck writes. Used by the tests of the calendar; nothing
is asked outside.

Every word a test must never find in a log or a file holds `MARK`.
"""
from __future__ import annotations

import copy
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from backend.google_calendar import google_transport

MARK = "zzprivate"
WORK = f"{MARK}-work@example.com"
HOME = f"{MARK}-home@example.com"
#: What the token's door gives for the code `GRANTED_CODE`. Every one holds `MARK` but the scope, which a run prints.
GRANTED_CODE = f"{MARK}-code"
GRANTED_REFRESH = f"{MARK}-granted-refresh"
GRANTED_SCOPE = "https://www.googleapis.com/auth/calendar.readonly https://www.googleapis.com/auth/calendar.events"
EVENTS_PATH = "/calendar/v3/calendars/primary/events"
KEY = {"client_id": f"{MARK}-client", "client_secret": f"{MARK}-secret", "refresh_token": f"{MARK}-refresh"}


def timed(event_id: str, title: str, day: str) -> dict:
    return {"id": event_id, "summary": f"{MARK} {title}", "location": f"{MARK} room", "description": f"{MARK} notes",
            "start": {"dateTime": f"{day}T10:00:00+09:00"}, "end": {"dateTime": f"{day}T11:00:00+09:00"}}


def whole_day(event_id: str, title: str, day: str, day_after: str) -> dict:
    return {"id": event_id, "summary": f"{MARK} {title}", "start": {"date": day}, "end": {"date": day_after}}


class StandInGoogle:
    """Two calendars; the list of calendars and the events of the first come in two pages each."""

    def __init__(self) -> None:
        self.calendar_pages = [[{"id": WORK, "backgroundColor": "#9fe1e7"}], [{"id": HOME}]]
        self.event_pages = {
            WORK: [[timed("w1", "review", "2026-03-02")], [timed("w2", "lunch", "2026-03-03")]],
            HOME: [[whole_day("h1", "trip", "2026-03-04", "2026-03-06")]],
        }
        #: The keys the token's door accepts.
        self.refresh_tokens = {KEY["refresh_token"], GRANTED_REFRESH}
        self.tokens_given: list[str] = []
        #: The key (its refresh token) each request of the calendar API was made with.
        self.keys_read_with: list[str] = []
        self._key_of_token: dict[str, str] = {}
        self.refused_tokens: set[str] = set()
        #: calendar id → the answer its events give instead: (status, body)
        self.broken: dict[str, tuple[int, str]] = {}
        #: The answer the list of calendars gives instead: (status, body)
        self.broken_list: tuple[int, str] | None = None
        #: (path, query) of every request of the calendar API
        self.asked: list[tuple[str, dict[str, str]]] = []
        #: The codes the token's door swaps for a key, and the forms it was asked with.
        self.codes = {GRANTED_CODE}
        self.exchanged: list[dict[str, str]] = []
        #: What the room answers on each read of the event, one after the other; the last answer is kept.
        self.room_answers = ["needsAction", "needsAction", "accepted"]
        #: (method, path, query) of every request of the primary calendar's events, and the bodies that were inserted.
        self.event_requests: list[tuple[str, str, dict[str, str]]] = []
        self.inserted: list[dict] = []
        #: The status the insert, the read or the delete is refused with instead (None: they work).
        self.refuse_insert: int | None = None
        self.fail_reads: int | None = None
        self.refuse_delete: int | None = None
        #: How a deleted event answers a read: cancelled (200), or gone (404).
        self.deleted_answer = "cancelled"
        self.deleted: set[str] = set()
        self._reads = 0
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self))
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def give_token(self, form: dict[str, str]) -> tuple[int, str]:
        if form.get("grant_type") == "authorization_code":
            self.exchanged.append(form)
            if form.get("code") not in self.codes:
                return 400, json.dumps({"error": "invalid_grant", "error_description": f"{MARK} refused"})
            self.tokens_given.append(f"{MARK}-access-{len(self.tokens_given) + 1}")
            return 200, json.dumps({"access_token": self.tokens_given[-1], "expires_in": 3600, "scope": GRANTED_SCOPE,
                                    "refresh_token": GRANTED_REFRESH})
        if form.get("grant_type") != "refresh_token" or form.get("refresh_token") not in self.refresh_tokens:
            return 400, json.dumps({"error": "invalid_grant", "error_description": f"{MARK} refused"})
        token = f"{MARK}-access-{len(self.tokens_given) + 1}"
        self.tokens_given.append(token)
        self._key_of_token[token] = form["refresh_token"]
        return 200, json.dumps({"access_token": token, "expires_in": 3600})

    def answer(self, path: str, query: dict[str, str], token: str) -> tuple[int, str]:
        self.asked.append((path, query))
        if token not in self.tokens_given or token in self.refused_tokens:
            return 401, "{}"
        if path.startswith(EVENTS_PATH):
            return self.read_event(path, query)
        self.keys_read_with.append(self._key_of_token[token])
        if path == "/calendar/v3/users/me/calendarList":
            if self.broken_list:
                return self.broken_list
            pages = self.calendar_pages
        else:
            calendar = unquote(path.removeprefix("/calendar/v3/calendars/").removesuffix("/events"))
            if calendar in self.broken:
                return self.broken[calendar]
            pages = self.event_pages[calendar]
        number = int(query.get("pageToken", "0"))
        body: dict = {"items": pages[number]}
        if number + 1 < len(pages):
            body["nextPageToken"] = str(number + 1)
        return 200, json.dumps(body)


    def insert_event(self, query: dict[str, str], event: dict) -> tuple[int, str]:
        self.event_requests.append(("POST", EVENTS_PATH, query))
        if self.refuse_insert:
            return self.refuse_insert, "{}"
        self.inserted.append(event)
        event_id = f"event{len(self.inserted)}"
        guests = [{**guest, "responseStatus": "needsAction"} for guest in event.get("attendees", [])]
        return 200, json.dumps({**event, "id": event_id, "attendees": guests})

    def read_event(self, path: str, query: dict[str, str]) -> tuple[int, str]:
        self.event_requests.append(("GET", path, query))
        event_id = path.removeprefix(f"{EVENTS_PATH}/")
        if event_id in self.deleted:
            return (200, json.dumps({"id": event_id, "status": "cancelled"})) if self.deleted_answer == "cancelled" else (404, "{}")
        if self.fail_reads:
            return self.fail_reads, "{}"
        answer = self.room_answers[min(self._reads, len(self.room_answers) - 1)]
        self._reads += 1
        guests = [{**guest, "responseStatus": answer} for guest in self.inserted[-1].get("attendees", [])]
        return 200, json.dumps({**self.inserted[-1], "id": event_id, "attendees": guests})

    def delete_event(self, path: str, query: dict[str, str], if_match: str | None = None) -> tuple[int, str]:
        self.event_requests.append(("DELETE", path, query))
        if self.refuse_delete:
            return self.refuse_delete, "{}"
        self.deleted.add(path.removeprefix(f"{EVENTS_PATH}/"))
        return 204, ""


class StandInPrimaryCalendar(StandInGoogle):
    """The primary calendar of one login (its id is `WORK`): the events it is given and writes, listed by the read of the
    calendars too. A test changes what Google would decide later with `answer_room`, `finish_meeting` and `edit`."""

    def __init__(self) -> None:
        super().__init__()
        self.calendar_pages = [[{"id": WORK, "backgroundColor": "#9fe1e7", "summary": "Work"}]]
        self.events: dict[str, dict] = {}
        self.room_names: dict[str, str] = {}
        #: (method, event id or None, query, body or None, If-Match or None) of every write
        self.writes: list[tuple[str, str | None, dict[str, str], dict | None, str | None]] = []
        #: The status every write is refused with instead (None: they work).
        self.refuse_write: int | None = None
        #: Seconds the answer of the next write waits, after the write is made.
        self.delay_next_answer = 0.0
        #: Run once, right before the next change or deletion is judged (someone else was quicker).
        self.before_next_write = None
        self._version = 0

    def put(self, event_id: str, **fields: object) -> dict:
        """Keep an event of the operator's own, as if it were made in Google's screen."""
        event = {"id": event_id, "status": "confirmed", "eventType": "default", "organizer": {"email": WORK, "self": True},
                 "htmlLink": f"https://www.google.com/calendar/event?eid={event_id}", "summary": f"{MARK} {event_id}",
                 "start": {"dateTime": "2027-01-05T10:00:00+09:00"}, "end": {"dateTime": "2027-01-05T11:00:00+09:00"},
                 **fields}
        self.events[event_id] = event
        return self._bump(event)

    def edit(self, event_id: str, **fields: object) -> dict:
        self.events[event_id].update(fields)
        return self._bump(self.events[event_id])

    def answer_room(self, event_id: str, answer: str) -> None:
        for row in self.events[event_id]["attendees"]:
            if row.get("resource"):
                row["responseStatus"] = answer
        self._bump(self.events[event_id])

    def finish_meeting(self, event_id: str, *, ok: bool = True) -> None:
        conference = self.events[event_id]["conferenceData"]
        conference["createRequest"]["status"] = {"statusCode": "success" if ok else "failure"}
        if ok:
            conference["entryPoints"] = [{"entryPointType": "video", "uri": f"https://meet.google.com/{event_id[:10]}"}]
        self._bump(self.events[event_id])

    def answer(self, path: str, query: dict[str, str], token: str) -> tuple[int, str]:
        if token not in self.tokens_given or token in self.refused_tokens:
            return super().answer(path, query, token)
        if path.startswith(f"{EVENTS_PATH}/"):
            event = self.events.get(unquote(path.removeprefix(f"{EVENTS_PATH}/")))
            return (404, "{}") if event is None else (200, json.dumps(event))
        if path.endswith("/events"):
            self.asked.append((path, query))
            items = [event if event["status"] != "cancelled" else {"id": event["id"], "status": "cancelled"}
                     for event in self.events.values()]
            return 200, json.dumps({"items": items, "nextSyncToken": f"sync-{self._version}"})
        return super().answer(path, query, token)

    def insert_event(self, query: dict[str, str], event: dict) -> tuple[int, str]:
        self.writes.append(("POST", event.get("id"), query, copy.deepcopy(event), None))
        if self.refuse_write:
            return self.refuse_write, "{}"
        if event["id"] in self.events:
            return 409, "{}"
        kept = {"status": "confirmed", "eventType": "default", "organizer": {"email": WORK, "self": True},
                "htmlLink": f"https://www.google.com/calendar/event?eid={event['id']}", **event}
        if "attendees" in kept:
            kept["attendees"] = self._answered(kept["attendees"])
        if "conferenceData" in kept:
            kept["conferenceData"] = self._asked_meeting(kept["conferenceData"])
        self.events[kept["id"]] = kept
        return self._written(kept)

    def patch_event(self, path: str, query: dict[str, str], body: dict, if_match: str | None) -> tuple[int, str]:
        event_id = unquote(path.removeprefix(f"{EVENTS_PATH}/"))
        self.writes.append(("PATCH", event_id, query, copy.deepcopy(body), if_match))
        refused = self._refusal(event_id, if_match)
        if refused:
            return refused, "{}"
        event = copy.deepcopy(self.events[event_id])
        for name, value in body.items():
            if value is None:
                event.pop(name, None)
            elif name in ("start", "end"):
                merged = {**event[name], **value}
                event[name] = {key: part for key, part in merged.items() if part is not None}
                if "date" in event[name] and "dateTime" in event[name]:
                    return 400, "{}"
            elif name == "attendees":
                event[name] = self._answered(value)
            elif name == "conferenceData":
                event[name] = self._asked_meeting(value)
            else:
                event[name] = value
        self.events[event_id] = event
        return self._written(event)

    def delete_event(self, path: str, query: dict[str, str], if_match: str | None = None) -> tuple[int, str]:
        event_id = unquote(path.removeprefix(f"{EVENTS_PATH}/"))
        self.writes.append(("DELETE", event_id, query, None, if_match))
        refused = self._refusal(event_id, if_match)
        if refused:
            return refused, "{}"
        self.events[event_id]["status"] = "cancelled"
        self._bump(self.events[event_id])
        self._wait()
        return 204, ""

    def _refusal(self, event_id: str, if_match: str | None) -> int | None:
        if self.before_next_write is not None:
            run, self.before_next_write = self.before_next_write, None
            run()
        if self.refuse_write:
            return self.refuse_write
        if event_id not in self.events:
            return 404
        if self.events[event_id]["status"] == "cancelled":
            return 410
        return 412 if if_match is not None and if_match != self.events[event_id]["etag"] else None

    def _answered(self, rows: list[dict]) -> list[dict]:
        kept = []
        for row in rows:
            named = {"displayName": self.room_names[row["email"]]} if row["email"] in self.room_names else {}
            kept.append({"responseStatus": "needsAction", **named, **row})
        return kept

    def _asked_meeting(self, conference: dict) -> dict:
        return {"createRequest": {**conference["createRequest"], "status": {"statusCode": "pending"}}}

    def _written(self, event: dict) -> tuple[int, str]:
        answer = json.dumps(self._bump(event))
        self._wait()
        return 200, answer

    def _bump(self, event: dict) -> dict:
        self._version += 1
        event["etag"] = f'"{self._version}"'
        event["updated"] = f"2026-12-29T00:{self._version // 60:02d}:{self._version % 60:02d}.000Z"
        return event

    def _wait(self) -> None:
        seconds, self.delay_next_answer = self.delay_next_answer, 0.0
        time.sleep(seconds)


def _handler(google: StandInGoogle) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked = urlsplit(self.path)
            query = {name: values[0] for name, values in parse_qs(asked.query).items()}
            token = self.headers.get("Authorization", "").removeprefix("Bearer ")
            self._reply(*google.answer(asked.path, query, token))

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            asked = urlsplit(self.path)
            if asked.path == EVENTS_PATH:
                query = {name: values[0] for name, values in parse_qs(asked.query).items()}
                self._reply(*google.insert_event(query, json.loads(body)))
                return
            self._reply(*google.give_token({name: values[0] for name, values in parse_qs(body).items()}))

        def do_PATCH(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked = urlsplit(self.path)
            query = {name: values[0] for name, values in parse_qs(asked.query).items()}
            self._reply(*google.patch_event(asked.path, query, body, self.headers.get("If-Match")))

        def do_DELETE(self) -> None:
            asked = urlsplit(self.path)
            query = {name: values[0] for name, values in parse_qs(asked.query).items()}
            self._reply(*google.delete_event(asked.path, query, self.headers.get("If-Match")))

        def _reply(self, status: int, body: str) -> None:
            data = body.encode()
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if status != 204:
                    self.wfile.write(data)
            except ConnectionError:
                pass  # the caller gave up waiting

        def log_message(self, *args: object) -> None:
            """The stand-in writes no log of its own."""

    return Handler


def _stand_in_at_google(stand_in: StandInGoogle, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(google_transport, "TOKEN_URL", f"{stand_in.url}/token")
    monkeypatch.setattr(google_transport, "API_URL", f"{stand_in.url}/calendar/v3")
    monkeypatch.setenv("no_proxy", "127.0.0.1")


@pytest.fixture
def google(monkeypatch):
    stand_in = StandInGoogle()
    _stand_in_at_google(stand_in, monkeypatch)
    yield stand_in
    stand_in.close()


@pytest.fixture
def primary(monkeypatch):
    stand_in = StandInPrimaryCalendar()
    _stand_in_at_google(stand_in, monkeypatch)
    yield stand_in
    stand_in.close()


def write_key(path: Path, name: str = "refresh") -> Path:
    """A key file whose refresh token is `MARK-name`."""
    path.write_text(json.dumps({**KEY, "refresh_token": f"{MARK}-{name}"}))
    return path


@pytest.fixture
def key_file(tmp_path) -> Path:
    return write_key(tmp_path / "calendar-key.json")
