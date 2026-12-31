"""What the tests of the patrol's look share: the doors of `deck_env` with a clock that is moved by hand and tabs that are at work only when a test says so,
and the rows they make through the doors. Used by `test_ended_waits.py` and `test_blocked_rows.py`."""
from __future__ import annotations

from datetime import timedelta

import pytest

from backend.deck.doors import notice_sender, open_books, run_door
from backend.deck.rules import run_state
from backend.deck.rules.dates import format_time
from backend.deck.store import event_log, item_rows
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase, utc_now
from backend.deck.vocabulary import EventKind, State, WriterKind
from backend.deck.writer import Writer
from backend.tests.deck.builders import ACTUALS, DO_STORY, ESTIMATES, asked_form
from backend.tests.deck.deck_env import DECK_TIER_ID, deck_env, make_tree, wait_for  # noqa: F401

NEXT_CHECK = "2099-12-05"
HELD = "The other machine has to be looked at first"
QUESTION = {"question": "Which one?", "recommendation": "A", "candidates": ["A", "B"], "due": "2099-12-01", **asked_form(["A", "B"])}


@pytest.fixture
def world(deck_env, monkeypatch):
    """`deck_env` with a goal and a project, a clock (`later`) and the set of tabs that are at work (`working`)."""
    ahead = [timedelta()]
    monkeypatch.setattr(DeckDatabase, "now", lambda self: format_time(utc_now() + ahead[0]))
    working: set[str] = set()
    monkeypatch.setattr(run_door, "read_tab_work", lambda tab_id: run_state.TabWork(working=tab_id in working))
    monkeypatch.setattr(run_door, "is_busy", lambda tab_id: tab_id in working)
    deck_env.ahead, deck_env.working = ahead, working
    deck_env.project = make_tree(deck_env)["project"]
    settled()
    deck_env.typed.clear()
    return deck_env


def settled() -> bool:
    return wait_for(lambda: not notice_sender._tasks)


def pass_minutes(env, minutes: int = 1) -> None:
    env.ahead[0] += timedelta(minutes=minutes)


def patrol(env) -> None:
    """One look of the ten-minute patrol, and what it sent has arrived."""
    env.screen.portal.call(run_door.look_in_books)
    assert settled()


def later(env, minutes: int = 21) -> None:
    pass_minutes(env, minutes)
    patrol(env)


def screen_row(env, title: str, assignee: str = DECK_TIER_ID, needs: tuple[int, ...] = ()) -> int:
    """A task the operator makes on the screen (so the operator asked for it)."""
    pass_minutes(env)
    made = env.screen.post("/deck/operator/items", json={"book": "personal", "fields": {
        "level": "task", "parent_id": env.project, "title": title, "assignee": assignee, "done_condition": "it works",
        "start_planned": "2099-12-01", "due": "2099-12-20", **ESTIMATES, **ACTUALS}})
    item = made.json()["item"]["id"]
    for other in needs:
        screen_line(env, item, other)
    return item


def tab_row(env, title: str, assignee: str = DECK_TIER_ID, needs: tuple[int, ...] = (), tab: str = "ses_deck",
            operator_said: bool = False) -> int:
    """A task a tab makes: on its own, or on the operator's words with `operator_said`."""
    pass_minutes(env)
    made = env.client.post("/deck/items", json={"tab": tab, "book": "personal", "depends": list(needs), "operator_said": operator_said, "fields": {
        "level": "task", "no_depends": not needs, "parent_id": env.project, "title": title, "assignee": assignee, "done_condition": "it works",
        "start_planned": "2099-12-01", "due": "2099-12-20", **ESTIMATES, **ACTUALS, **({"hold_reason": HELD} if operator_said else {}),
        **(DO_STORY if assignee == "operator" else {})}})
    assert made.status_code == 200, made.json()
    return made.json()["item"]["id"]


def screen_line(env, item: int, other: int) -> None:
    pass_minutes(env)
    assert env.screen.post("/deck/operator/links", json={"book": "personal", "item_id": item, "kind": "depends", "other_id": other}).status_code == 200


def tab_line(env, item: int, other: int, hold_reason: str | None = None, tab: str = "ses_deck") -> int:
    pass_minutes(env)
    made = env.client.post("/deck/links", json={"tab": tab, "book": "personal", "item_id": item, "kind": "depends", "other_id": other,
                                                "hold_reason": hold_reason})
    assert made.status_code == 200, made.json()
    assert settled()
    return made.json()["link"]["id"]


def cut(env, link: int, tab: str = "ses_deck") -> None:
    pass_minutes(env)
    assert env.client.delete(f"/deck/links/personal/{link}", params={"tab": tab}).status_code == 200
    assert settled()


def move(env, item: int, to: str, tab: str = "ses_deck", **fields) -> None:
    pass_minutes(env)
    answer = env.client.post(f"/deck/items/personal/{item}/state", json={"tab": tab, "to": to, **fields})
    assert answer.status_code == 200, answer.json()
    assert settled()


def wait(env, item: int, waiting_on: str | None = None, condition: str | None = None, tab: str = "ses_deck", **fields) -> None:
    move(env, item, "waiting", tab=tab, waiting_on=waiting_on, wait_condition=condition, next_check=NEXT_CHECK, hold_reason=HELD, **fields)


def change(env, item: int, tab: str = "ses_deck", **changes) -> None:
    pass_minutes(env)
    answer = env.client.patch(f"/deck/items/personal/{item}", json={"tab": tab, "changes": changes})
    assert answer.status_code == 200, answer.json()
    assert settled()


def waited_while_running(env, item: int, waiting_on: str = "a supplier") -> None:
    """The row of the run put to wait by its tab, as a book holds it from before the run refused that."""
    database = open_books.database_of(read_declarations().find("personal"))
    writer = Writer(WriterKind.TAB, "ses_deck", tier=DECK_TIER_ID)
    pass_minutes(env)
    with database.transaction() as connection:
        before, now = item_rows.get(connection, item), database.now()
        item_rows.replace(connection, before.with_changes(state=State.WAITING, waiting_on=waiting_on, next_check=NEXT_CHECK, updated_at=now))
        event_log.append(connection, item, now, writer, EventKind.STATE_CHANGED, {"from": before.state.value, "to": State.WAITING.value})
        event_log.append(connection, item, now, writer, EventKind.FIELDS_CHANGED, {"waiting_on": {"from": None, "to": waiting_on}})


def close(env, item: int) -> None:
    """The operator closes the row on the screen."""
    pass_minutes(env)
    assert env.screen.post(f"/deck/operator/items/personal/{item}/state", json={"to": "done", "evidence": "x https://example.test/proof"}).status_code == 200
    assert settled()


def start(env, item: int, tab: str = "ses_deck") -> None:
    pass_minutes(env)
    assert env.client.post(f"/deck/items/personal/{item}/start", json={"tab": tab, "session_id": f"conv-{tab}"}).status_code == 200
    assert settled()


def press(env, *items: int) -> None:
    pass_minutes(env)
    rows = [{"book": "personal", "item": item} for item in items]
    assert env.screen.post(run_door.RUN_PATH, json={"rows": rows}).status_code == 200
    assert settled()


def stop(env, *items: int) -> None:
    pass_minutes(env)
    rows = [{"book": "personal", "item": item} for item in items]
    assert env.screen.post(run_door.STOP_PATH, json={"rows": rows}).status_code == 200
    assert settled()


def row_of(env, item: int) -> dict:
    books = env.screen.get("/deck/operator/items", params={"book": "personal"}).json()["books"]
    return next(row for book in books for row in book["items"] if row["id"] == item)


def record_of(env, item: int) -> list[dict]:
    return env.client.get(f"/deck/items/personal/{item}/record", params={"tab": "ses_deck"}).json()["events"]


def told(env, kind: str, item: int | None = None) -> list[tuple[str, str]]:
    """`(tab, text)` of the notices of `kind` that reached a tab, those of the row `item` when one is named."""
    return [(tab, text) for tab, text in env.typed if f'kind="{kind}"' in text and (item is None or f'item="{item}"' in text)]
