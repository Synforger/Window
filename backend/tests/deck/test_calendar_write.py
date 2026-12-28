"""What the operator writes into a company calendar from the screen (`/deck/operator/calendar/...`), against a Google that
stands in on this machine: adding with a room and a meeting, a send repeated, a version that has passed, the people among
the guests, whole days and times, events that are read only, what Google settles later, deletion, what is refused and what
fails, the book saying at once what was written, and nothing of an event in a log."""
from __future__ import annotations

import logging
import threading

import pytest

from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors.open_books import database_of
from backend.deck.service import calendar_service, calendar_sync_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.google_calendar import google_transport
from backend.google_calendar.change_reader import ChangeReader
from backend.tests.deck.calendar_builders import WORK as SOURCE_WORK
from backend.tests.deck.calendar_builders import KEY_FILE, StandInSource, gone, read, timed
from backend.tests.deck.deck_env import deck_env  # noqa: F401
from backend.tests.google_calendar.stand_in_google import MARK, WORK, primary, write_key  # noqa: F401

NEW_ID = "0123456789abcdef0123456789abcdef"
ROOM = "c_1111@resource.calendar.google.com"
OTHER_ROOM = "c_2222@resource.calendar.google.com"
PEOPLE = [{"email": WORK, "self": True, "organizer": True, "responseStatus": "accepted"},
          {"email": f"{MARK}-aki@example.com", "displayName": f"{MARK} Aki", "responseStatus": "declined", "optional": True,
           "comment": f"{MARK} later"},
          {"email": f"{MARK}-bo@example.com", "responseStatus": "needsAction", "additionalGuests": 2}]
EVENTS = "/deck/operator/calendar/events"
RANGE = {"from": "2027-01-01T00:00:00+09:00", "to": "2027-02-01T00:00:00+09:00"}


@pytest.fixture
def env(deck_env, primary, tmp_path):  # noqa: F811
    """The company book reads and writes the stand-in's calendar; `personal` only reads it."""
    reading = str(write_key(tmp_path / "read-key.json", "refresh"))
    writing = str(write_key(tmp_path / "write-key.json", "granted-refresh"))
    deck_env.guard.configure(deck_calendars={"company": {"credentials_file": reading, "write_credentials_file": writing},
                                             "personal": {"credentials_file": reading}})
    deck_env.google = primary
    return deck_env


def event(**fields: object) -> dict:
    return {"book": "company", "id": NEW_ID, "title": f"{MARK} review", "start": "2027-01-05T10:00:00+09:00",
            "end": "2027-01-05T11:00:00+09:00", "all_day": False, **fields}


def add(env, **fields: object) -> dict:
    answer = env.screen.post(EVENTS, json=event(**fields))
    assert answer.status_code == 200, answer.text
    return answer.json()["event"]


def load(env, event_id: str = NEW_ID) -> dict:
    answer = env.screen.get(f"{EVENTS}/company/{event_id}")
    assert answer.status_code == 200, answer.text
    return answer.json()["event"]


def change(env, etag: str, event_id: str = NEW_ID, **fields: object):
    return env.screen.patch(f"{EVENTS}/company/{event_id}", json={"etag": etag, **fields})


def delete(env, etag: str, event_id: str = NEW_ID):
    return env.screen.delete(f"{EVENTS}/company/{event_id}", params={"etag": etag})


def refusal(answer) -> tuple[int, str, dict]:
    detail = answer.json()["detail"]
    return answer.status_code, detail["code"], detail.get("params", {})


def shown(env) -> list[dict]:
    """The events of the company book as the screen's calendar reads them."""
    answer = env.screen.get("/deck/operator/calendar", params={**RANGE, "book": "company"})
    assert answer.status_code == 200, answer.text
    return answer.json()["events"]


def company_book() -> tuple[BookDeclaration, DeckDatabase]:
    declaration = read_declarations().find("company")
    return declaration, database_of(declaration)


def test_an_event_is_added_with_its_room_and_meeting_and_the_book_says_it_at_once(env):
    env.google.room_names[ROOM] = f"{MARK} Room A"
    assert shown(env) == []
    lists_read = len([path for path, _ in env.google.asked if path.endswith("/events")])
    made = add(env, room=ROOM, meet=True, location=f"{MARK} 4F", description=f"{MARK} agenda\nsecond")
    assert made == {
        "id": NEW_ID, "etag": made["etag"], "book": "company", "title": f"{MARK} review", "start": "2027-01-05T10:00:00+09:00",
        "end": "2027-01-05T11:00:00+09:00", "all_day": False, "location": f"{MARK} 4F", "description": f"{MARK} agenda\nsecond",
        "description_has_format": False, "editable": True, "why_not": None, "guest_count": 0,
        "rooms": [{"email": ROOM, "name": f"{MARK} Room A", "state": "asked"}], "meeting": {"state": "making", "url": None},
        "html_link": f"https://www.google.com/calendar/event?eid={NEW_ID}"}
    (method, event_id, query, body, if_match), = env.google.writes
    assert (method, event_id, if_match) == ("POST", NEW_ID, None)
    assert query == {"conferenceDataVersion": "1", "supportsAttachments": "true", "sendUpdates": "none"}
    assert body["attendees"] == [{"email": ROOM, "resource": True}]
    assert body["conferenceData"] == {"createRequest": {"requestId": NEW_ID, "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
    assert [(entry["id"], entry["title"], entry["location"]) for entry in shown(env)] == [(NEW_ID, f"{MARK} review", f"{MARK} 4F")]
    assert len([path for path, _ in env.google.asked if path.endswith("/events")]) == lists_read


def test_what_was_written_comes_back_with_the_next_read_of_the_calendar_and_stays_one_entry(env, tmp_path):
    shown(env)
    add(env)
    declaration, database = company_book()
    calendar_sync_service.sync_book(database, tmp_path / "read-key.json", ChangeReader())
    assert [(entry["id"], entry["calendar_name"]) for entry in shown(env)] == [(NEW_ID, "Work")]


def test_a_send_repeated_after_a_lost_answer_makes_one_event_and_writes_what_was_sent(env, monkeypatch):
    monkeypatch.setattr(google_transport, "TIMEOUT_SEC", 0.3)
    env.google.delay_next_answer = 1.0
    lost = env.screen.post(EVENTS, json=event(room=ROOM, meet=True))
    assert refusal(lost)[:2] == (502, "calendar_unreachable")
    again = add(env, room=ROOM, meet=True)
    assert list(env.google.events) == [NEW_ID] and again["title"] == f"{MARK} review"
    # the meeting that is being made is not asked for again, and the room's row is left as it is
    patched = env.google.writes[-1]
    assert patched[0] == "PATCH" and "conferenceData" not in patched[3] and "attendees" not in patched[3]
    edited = add(env, title=f"{MARK} review 2")
    assert list(env.google.events) == [NEW_ID] and edited["title"] == f"{MARK} review 2"
    assert edited["rooms"] == [] and edited["meeting"] == {"state": "none", "url": None}
    assert [entry["title"] for entry in shown(env)] == [f"{MARK} review 2"]


def test_an_id_whose_event_was_deleted_since_is_gone_and_is_not_brought_back(env):
    made = add(env)
    assert delete(env, made["etag"]).status_code == 200
    assert refusal(env.screen.post(EVENTS, json=event()))[:2] == (404, "calendar_event_gone")
    assert env.google.events[NEW_ID]["status"] == "cancelled"


def test_a_version_that_has_passed_is_not_written_over_and_the_answer_holds_the_event_as_it_is(env):
    made = add(env)
    env.google.edit(NEW_ID, summary=f"{MARK} moved by someone")
    writes = len(env.google.writes)
    for answer in (change(env, made["etag"], title=f"{MARK} mine"), delete(env, made["etag"])):
        status, code, params = refusal(answer)
        assert (status, code, params["event"]["title"]) == (409, "calendar_event_changed", f"{MARK} moved by someone")
    assert len(env.google.writes) == writes
    assert [entry["title"] for entry in shown(env)] == [f"{MARK} moved by someone"]
    assert change(env, params["event"]["etag"], title=f"{MARK} mine").json()["event"]["title"] == f"{MARK} mine"


@pytest.mark.parametrize("write", ["change", "delete"])
def test_a_change_made_between_the_read_and_the_write_is_refused_by_google_and_answered_as_changed(env, write):
    made = add(env)
    env.google.before_next_write = lambda: env.google.edit(NEW_ID, summary=f"{MARK} quicker")
    answer = change(env, made["etag"], title=f"{MARK} mine") if write == "change" else delete(env, made["etag"])
    status, code, params = refusal(answer)
    assert (status, code, params["event"]["title"]) == (409, "calendar_event_changed", f"{MARK} quicker")
    assert env.google.writes[-1][4] == made["etag"]
    assert env.google.events[NEW_ID]["status"] == "confirmed" and env.google.events[NEW_ID]["summary"] == f"{MARK} quicker"


def test_the_rows_of_the_people_stay_as_google_gave_them_and_every_guest_is_told(env):
    env.google.put("meeting", attendees=[*PEOPLE, {"email": ROOM, "resource": True, "responseStatus": "accepted"}])
    found = load(env, "meeting")
    assert found["guest_count"] == 2 and [room["state"] for room in found["rooms"]] == ["accepted"]
    moved = change(env, found["etag"], "meeting", room=OTHER_ROOM).json()["event"]
    assert env.google.writes[-1][3] == {"attendees": [*PEOPLE, {"email": OTHER_ROOM, "resource": True}]}
    assert env.google.writes[-1][2]["sendUpdates"] == "all"
    assert moved["rooms"] == [{"email": OTHER_ROOM, "name": OTHER_ROOM, "state": "asked"}]
    without = change(env, moved["etag"], "meeting", room=None).json()["event"]
    assert env.google.writes[-1][3] == {"attendees": PEOPLE} and without["rooms"] == []
    assert delete(env, without["etag"], "meeting").status_code == 200
    assert env.google.writes[-1][2]["sendUpdates"] == "all"


def test_only_the_fields_that_changed_are_sent(env):
    env.google.put("noted", description="<p><b>agenda</b></p>", location=f"{MARK} 4F")
    found = load(env, "noted")
    assert found["description"] == "agenda" and found["description_has_format"] is True
    same = change(env, found["etag"], "noted", title=found["title"], description="agenda")
    assert same.status_code == 200 and env.google.writes == []
    change(env, found["etag"], "noted", title=f"{MARK} renamed", description="agenda")
    assert env.google.writes[-1][3] == {"summary": f"{MARK} renamed"} and env.google.writes[-1][4] == found["etag"]
    assert env.google.events["noted"]["description"] == "<p><b>agenda</b></p>"


def test_a_description_typed_with_signs_of_a_tag_reads_back_as_typed_and_null_clears_a_text(env):
    typed = "if a<b> then\n& more &amp; more"
    made = add(env, description=typed, location=f"{MARK} 4F")
    assert made["description"] == typed
    cleared = change(env, made["etag"], description=None, location=None).json()["event"]
    assert (cleared["description"], cleared["location"]) == (None, None)
    assert env.google.writes[-1][3] == {"description": None, "location": None}


def test_an_event_goes_from_times_to_whole_days_and_back(env):
    made = add(env)
    assert refusal(change(env, made["etag"], all_day=True, start="2027-01-06"))[1:] == ("calendar_bad_event", {"field": "end"})
    days = change(env, made["etag"], all_day=True, start="2027-01-06", end="2027-01-08").json()["event"]
    assert (days["start"], days["end"], days["all_day"]) == ("2027-01-06", "2027-01-08", True)
    assert env.google.events[NEW_ID]["start"] == {"date": "2027-01-06"}
    later = change(env, days["etag"], end="2027-01-09").json()["event"]
    assert env.google.writes[-1][3] == {"end": {"date": "2027-01-09", "dateTime": None}} and later["end"] == "2027-01-09"
    timed_again = change(env, later["etag"], all_day=False, start="2027-01-06T09:00:00+09:00",
                         end="2027-01-06T10:00:00+09:00").json()["event"]
    assert env.google.events[NEW_ID]["end"] == {"dateTime": "2027-01-06T10:00:00+09:00"} and timed_again["all_day"] is False
    assert refusal(change(env, timed_again["etag"], start="2027-01-06T11:00:00+09:00"))[2] == {"field": "end"}
    assert [(entry["start"], entry["all_day"]) for entry in shown(env)] == [("2027-01-06T09:00:00+09:00", False)]


@pytest.mark.parametrize(("why_not", "fields"), [
    ("not_organizer", {"organizer": {"email": f"{MARK}-other@example.com"}}),
    ("recurring", {"recurringEventId": "series"}),
    ("recurring", {"recurrence": ["RRULE:FREQ=WEEKLY"]}),
    ("kind", {"eventType": "outOfOffice"}),
])
def test_an_event_of_another_a_repeating_one_and_one_of_another_kind_are_read_only(env, why_not, fields):
    env.google.put("theirs", **fields)
    found = load(env, "theirs")
    assert (found["editable"], found["why_not"]) == (False, why_not)
    for answer in (change(env, found["etag"], "theirs", title="x"), delete(env, found["etag"], "theirs")):
        assert refusal(answer) == (403, "calendar_event_read_only", {"why_not": why_not})
    assert env.google.writes == []


def test_a_room_goes_from_asked_to_accepted_or_declined_and_a_declined_one_can_be_asked_again(env):
    add(env, room=ROOM)
    assert [room["state"] for room in load(env)["rooms"]] == ["asked"]
    env.google.answer_room(NEW_ID, "accepted")
    assert [room["state"] for room in load(env)["rooms"]] == ["accepted"]
    env.google.answer_room(NEW_ID, "declined")
    declined = load(env)
    assert [room["state"] for room in declined["rooms"]] == ["declined"]
    again = change(env, declined["etag"], room=ROOM).json()["event"]
    assert env.google.writes[-1][3] == {"attendees": [{"email": ROOM, "resource": True}]}
    assert [room["state"] for room in again["rooms"]] == ["asked"]


def test_a_meeting_goes_from_making_to_ready_or_failed_and_is_taken_off(env):
    shown(env)
    made = add(env, meet=True)
    assert made["meeting"] == {"state": "making", "url": None}
    env.google.finish_meeting(NEW_ID)
    ready = load(env)
    assert ready["meeting"]["state"] == "ready" and ready["meeting"]["url"].startswith("https://meet.google.com/")
    assert [entry["meeting_url"] for entry in shown(env)] == [ready["meeting"]["url"]]
    off = change(env, ready["etag"], meet=False).json()["event"]
    assert env.google.writes[-1][3] == {"conferenceData": None} and off["meeting"] == {"state": "none", "url": None}
    asked = change(env, off["etag"], meet=True).json()["event"]
    assert asked["meeting"]["state"] == "making" and env.google.writes[-1][2]["conferenceDataVersion"] == "1"
    env.google.finish_meeting(NEW_ID, ok=False)
    assert load(env)["meeting"] == {"state": "failed", "url": None}


def test_a_deleted_event_leaves_the_book_and_one_that_is_gone_already_is_deleted(env, tmp_path):
    shown(env)
    made = add(env)
    assert delete(env, made["etag"]).json() == {"ok": True}
    assert env.google.writes[-1][4] == made["etag"] and env.google.writes[-1][2] == {"sendUpdates": "none"}
    assert shown(env) == []
    assert delete(env, made["etag"]).json() == {"ok": True}
    assert delete(env, "any", "never-there").json() == {"ok": True}
    assert refusal(change(env, made["etag"], title="x"))[:2] == (404, "calendar_event_gone")
    calendar_sync_service.sync_book(company_book()[1], tmp_path / "read-key.json", ChangeReader())
    assert shown(env) == []


def test_a_reading_of_an_event_this_calendar_does_not_hold_takes_nothing_from_the_book(env):
    shown(env)
    add(env)
    held = env.google.events.pop(NEW_ID)
    assert refusal(env.screen.get(f"{EVENTS}/company/{NEW_ID}"))[:2] == (404, "calendar_event_gone")
    assert [entry["id"] for entry in shown(env)] == [held["id"]]


def test_what_google_refuses_and_what_does_not_answer_are_told_apart(env, monkeypatch):
    made = add(env)
    env.google.refuse_write = 403
    for answer in (env.screen.post(EVENTS, json=event(id="f" * 32)), change(env, made["etag"], title="x"), delete(env, made["etag"])):
        assert refusal(answer)[:2] == (502, "calendar_write_refused")
    env.google.refuse_write = 500
    assert refusal(change(env, made["etag"], title="x"))[:2] == (502, "calendar_unreachable")
    env.google.refuse_write = None
    monkeypatch.setattr(google_transport, "TIMEOUT_SEC", 0.3)
    env.google.delay_next_answer = 1.0
    assert refusal(change(env, made["etag"], title="x"))[:2] == (502, "calendar_unreachable")


def test_a_write_that_google_made_succeeds_even_when_the_book_cannot_take_it(env, monkeypatch, caplog):
    def broken(*arguments: object) -> None:
        raise OSError(f"{MARK} disk")

    monkeypatch.setattr(calendar_sync_service, "keep_written", broken)
    with caplog.at_level(logging.INFO):
        assert add(env)["id"] == NEW_ID
    assert "not kept in the book reason=error_OSError" in caplog.text


def test_a_field_that_is_wrong_is_named_and_nothing_is_asked_of_google(env):
    wrong = [({"id": "XYZ"}, "id"), ({"title": "  "}, "title"), ({"start": "2027-01-05T10:00:00"}, "start"),
             ({"end": "2027-01-05T09:00:00+09:00"}, "end"), ({"all_day": True}, "start"),
             ({"room": "someone@example.com"}, "room"), ({"room": "@resource.calendar.google.com"}, "room")]
    for fields, named in wrong:
        assert refusal(env.screen.post(EVENTS, json=event(**fields))) == (400, "calendar_bad_event", {"field": named})
    assert refusal(delete(env, "")) == (400, "calendar_bad_event", {"field": "etag"})
    assert env.google.asked == [] and env.google.writes == []


def test_only_a_book_of_this_machine_with_a_key_to_write_with_is_written(env, monkeypatch):
    answer = env.screen.get("/deck/operator/calendar", params=RANGE).json()
    assert {line["book"]: line["can_write"] for line in answer["books"]} == {"company": True, "personal": False}
    for asked in (env.screen.post(EVENTS, json=event(book="personal")), env.screen.get(f"{EVENTS}/personal/x"),
                  env.screen.patch(f"{EVENTS}/personal/x", json={"etag": "1"}),
                  env.screen.delete(f"{EVENTS}/personal/x", params={"etag": "1"})):
        assert refusal(asked)[:2] == (409, "calendar_not_writable")
    assert refusal(env.screen.post(EVENTS, json=event(book="no-such")))[:2] == (404, "deck_unknown_book")
    folder = env.root / "books"
    (folder / "away.txt").write_text(f"away peer:desk {env.root / 'away'} -\n")
    assert refusal(env.screen.post(EVENTS, json=event(book="away")))[:2] == (409, "calendar_not_writable")
    assert refusal(env.screen.get("/deck/operator/calendar/rooms", params={"book": "away"}))[:2] == (409, "calendar_not_writable")
    assert env.google.writes == []


def test_the_doors_answer_the_operators_screen_only(env):
    for answer in (env.public.post(EVENTS, json=event()), env.public.get(f"{EVENTS}/company/{NEW_ID}"),
                   env.public.patch(f"{EVENTS}/company/{NEW_ID}", json={"etag": "1"}),
                   env.public.delete(f"{EVENTS}/company/{NEW_ID}", params={"etag": "1"}),
                   env.public.get("/deck/operator/calendar/rooms", params={"book": "company"})):
        assert refusal(answer)[:2] == (403, "deck_local_only")
    assert env.google.asked == [] and env.google.writes == []


def test_the_rooms_offered_are_those_the_events_of_the_book_have_had_the_latest_first(env):
    env.google.put("older", attendees=[{"email": ROOM, "resource": True, "displayName": f"{MARK} Room A"}])
    env.google.put("newer", attendees=[*PEOPLE, {"email": OTHER_ROOM, "resource": True}])
    shown(env)
    asked = len(env.google.asked)
    answer = env.screen.get("/deck/operator/calendar/rooms", params={"book": "company"})
    assert answer.json() == {"rooms": [{"email": OTHER_ROOM, "name": OTHER_ROOM}, {"email": ROOM, "name": f"{MARK} Room A"}]}
    assert len(env.google.asked) == asked


def test_the_log_says_the_kind_and_the_time_and_nothing_of_the_event(env, caplog):
    with caplog.at_level(logging.DEBUG, logger="backend"):
        made = add(env, room=ROOM, location=f"{MARK} 4F", description=f"{MARK} agenda")
        load(env)
        changed = change(env, made["etag"], title=f"{MARK} other").json()["event"]
        change(env, made["etag"], title=f"{MARK} late")
        env.google.refuse_write = 403
        change(env, changed["etag"], title=f"{MARK} refused")
        env.google.refuse_write = None
        delete(env, changed["etag"])
    lines = [record.getMessage() for record in caplog.records if record.name.startswith("backend.")]
    assert any(line.startswith("deck calendar write: kind=add done ms=") for line in lines)
    assert any(line.startswith("deck calendar write: kind=change refused=calendar_event_changed ms=") for line in lines)
    assert any(line.startswith("deck calendar write: kind=change failed reason=api_http_403 ms=") for line in lines)
    assert not [line for line in lines if MARK in line or ROOM in line]


def test_what_is_written_waits_for_a_read_that_runs_so_the_older_read_does_not_bring_it_back():
    reading, go_on = threading.Event(), threading.Event()

    class Slow(StandInSource):
        def read_changes(self, *arguments):
            answer = super().read_changes(*arguments)
            reading.set()
            go_on.wait(5)
            return answer

    with DeckDatabase.open(MEMORY_PATH) as book:
        source = Slow([SOURCE_WORK], {SOURCE_WORK.id: [read(timed("w1", "old"), token="a", full=True)]})
        sync = threading.Thread(target=calendar_sync_service.sync_book, args=(book, KEY_FILE, source))
        sync.start()
        assert reading.wait(5)
        removal = threading.Thread(target=calendar_sync_service.keep_written, args=(book, gone("w1"), None))
        removal.start()
        removal.join(0.2)
        assert removal.is_alive()
        go_on.set()
        sync.join(5)
        removal.join(5)
        assert not calendar_service.has_entries(book)
