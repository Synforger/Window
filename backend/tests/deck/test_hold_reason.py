"""Why a row the operator asked for is held back: a tab's write that puts it into a wait or moves a day of it past today says so in that same write, a write
missing any one of the conditions goes without, a row read shows the reason only while the row is held, and the column is added once."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from backend.deck.refused import Refused
from backend.deck.service import item_service, question_service, read_service
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.deck.store.migration_list import MIGRATIONS
from backend.deck.store.migration_steps import step_030_hold_reason
from backend.deck.store.migrations import MigrationInputs
from backend.deck.vocabulary import OPERATOR, State
from backend.deck.writer import CHECK_WRITER, CLIENT_WRITER_ID, Writer, WriterKind
from backend.tests.deck.builders import ESTIMATES, HUMAN, asked_form, build_tree, project, tab, task, estimated
from backend.tests.deck.deck_env import deck_env, make_tree  # noqa: F401

ALPHA = tab("alpha", "ses_alpha")
MISSING = ["missing_field:hold_reason"]
REASON = "The other side answers next week"
TODAY = "2026-12-01"
LATER = "2026-12-09"


def codes(write) -> list[str]:
    with pytest.raises(Refused) as refused:
        write()
    return list(refused.value.codes)


@pytest.fixture
def book(database) -> tuple[DeckDatabase, dict[str, int]]:
    return database, build_tree(database)


def asked(database, ids, **fields) -> int:
    """A task the operator made, of the tier `alpha`, due and starting today."""
    values = {"parent_id": ids["project"], "assignee": "alpha", "start_planned": TODAY, "due": TODAY, **ESTIMATES, **fields}
    return item_service.create_item(database, HUMAN, task(**values)).id


def wait(database, writer, item_id: int, **changes):
    return item_service.move_state(database, writer, item_id, State.WAITING, changes={"next_check": LATER, **changes})


def test_each_write_that_holds_an_asked_for_row_says_why_in_the_same_write(book) -> None:
    database, ids = book
    item_id = asked(database, ids)

    assert codes(lambda: wait(database, ALPHA, item_id)) == MISSING
    assert codes(lambda: item_service.move_state(database, ALPHA, item_id, State.SOMEDAY)) == MISSING
    assert codes(lambda: item_service.update_item(database, ALPHA, item_id, {"due": LATER})) == MISSING
    assert codes(lambda: item_service.update_item(database, ALPHA, item_id, {"start_planned": "2026-12-05", "due": LATER, "hold_reason": "  "})) == MISSING
    assert read_service.get_item(database, item_id).due == TODAY

    assert wait(database, ALPHA, item_id, hold_reason=REASON).item.hold_reason == REASON
    assert item_service.update_item(database, ALPHA, item_id, {"due": LATER, "hold_reason": REASON}).item.due == LATER
    assert codes(lambda: item_service.update_item(database, ALPHA, item_id, {"due": "2026-12-10"})) == MISSING
    assert item_service.update_item(database, ALPHA, item_id, {"next_step": "ask again"}).item.due == LATER


def test_a_new_row_that_keeps_the_request_and_is_due_later_says_why(book) -> None:
    database, ids = book
    new = estimated(task(parent_id=ids["project"], assignee="alpha", start_planned=TODAY, due=LATER, request_text="please do it"))

    assert codes(lambda: item_service.create_item(database, ALPHA, new)) == MISSING
    assert codes(lambda: item_service.create_item(database, ALPHA.with_operator_said("do it"), new.with_changes(request_text=None))) == MISSING
    assert item_service.create_item(database, ALPHA, new.with_changes(hold_reason=REASON)).hold_reason == REASON
    assert item_service.create_item(database, ALPHA, new.with_changes(due=TODAY)).due == TODAY


@pytest.mark.parametrize("writer", [HUMAN, CHECK_WRITER, Writer(WriterKind.TAB, CLIENT_WRITER_ID)], ids=["operator", "deck", "client"])
def test_a_write_that_is_not_a_tabs_is_not_asked(book, writer) -> None:
    database, ids = book
    item_id = asked(database, ids)

    assert item_service.update_item(database, writer, item_id, {"due": LATER}).item.due == LATER


def test_a_row_nobody_but_a_tab_asked_for_is_not_asked(book) -> None:
    database, ids = book

    assert wait(database, ALPHA, ids["task"]).item.state is State.WAITING


def test_another_level_a_proposal_and_a_row_of_the_operators_are_not_asked(book) -> None:
    database, ids = book
    project_id = item_service.create_item(database, HUMAN, project(parent_id=ids["goal"], title="other")).id
    proposed = asked(database, ids, state=State.PROVISIONAL)
    theirs = asked(database, ids, assignee=OPERATOR, due=TODAY, start_planned=TODAY)

    assert wait(database, ALPHA, project_id).item.state is State.WAITING
    assert item_service.update_item(database, ALPHA, proposed, {"due": LATER, "recommendation": None}).item.due == LATER
    assert item_service.update_item(database, ALPHA, theirs, {"due": LATER}).item.due == LATER


def test_a_question_put_to_the_operator_is_its_own_reason(book) -> None:
    database, ids = book
    item_id = asked(database, ids)

    put = question_service.ask_item(database, ALPHA, item_id, question="Which one?", recommendation="A", candidates=["A", "B"], due=LATER,
                                    **{name: value for name, value in asked_form(["A", "B"]).items()})

    assert put.item.state is State.WAITING and put.item.hold_reason is None
    assert item_service.update_item(database, ALPHA, item_id, {"due": LATER}).item.due == LATER


def test_a_reason_the_operator_cannot_read_is_refused(book) -> None:
    database, ids = book
    item_id = asked(database, ids)

    assert codes(lambda: wait(database, ALPHA, item_id, hold_reason="after #12 is in")) == ["unreadable_words:hold_reason:#12"]


def test_the_doors_take_the_reason_and_show_it_only_while_the_row_is_held(deck_env) -> None:  # noqa: F811
    today, later = date.today().isoformat(), (date.today() + timedelta(days=7)).isoformat()
    goal_id = make_tree(deck_env)["goal"]
    project_id = deck_env.screen.post("/deck/operator/items", json={"book": "personal", "fields": {
        "level": "project", "parent_id": goal_id, "title": "From today", "owner": "operator", "deliverable": "a repo", "done_condition": "merged",
        "purpose": "to ship", "origin": "https://example.test/talk", "start_planned": today, "due": "2099-12-25"}}).json()["item"]["id"]
    made = deck_env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "fields": {
        "level": "task", "parent_id": project_id, "title": "Held", "assignee": "me", "done_condition": "it works", "no_depends": True,
        "start_planned": today, "due": "2099-12-20", "request_text": "do it", **ESTIMATES}})
    assert made.status_code == 400 and made.json()["detail"]["params"]["codes"] == MISSING and "--hold-reason" in made.json()["detail"]["message"]
    item_id = deck_env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "fields": {
        "level": "task", "parent_id": project_id, "title": "Held", "assignee": "me", "done_condition": "it works", "no_depends": True,
        "start_planned": today, "due": "2099-12-20", "request_text": "do it", "hold_reason": REASON, **ESTIMATES}}).json()["item"]["id"]
    path = f"/deck/items/personal/{item_id}"

    def shown() -> str | None:
        return deck_env.client.get(path, params={"tab": "ses_deck"}).json()["item"]["hold_reason"]

    assert shown() == REASON
    assert deck_env.client.patch(path, json={"tab": "ses_deck", "changes": {"due": today}}).status_code == 200
    assert shown() is None
    waiting = {"tab": "ses_deck", "to": "waiting", "next_check": later}
    assert deck_env.client.post(f"{path}/state", json=waiting).json()["detail"]["params"]["codes"] == MISSING
    assert deck_env.client.post(f"{path}/state", json={**waiting, "hold_reason": "Waits for the reply"}).status_code == 200
    assert shown() == "Waits for the reply"
    assert deck_env.client.post(f"{path}/state", json={"tab": "ses_deck", "to": "cancelled", "reason": "not needed", "operator_said": True}).status_code == 200
    assert shown() is None


def test_the_column_is_added_once(tmp_path) -> None:
    path = tmp_path / "book.sqlite"
    with DeckDatabase.open(path, migrations_to_take=tuple(step for step in MIGRATIONS if step.version < step_030_hold_reason.STEP.version)) as old:
        with old.transaction() as connection:
            assert "hold_reason" not in {row[1] for row in connection.execute("PRAGMA table_info(items)")}
    with DeckDatabase.open(path) as database:
        with database.transaction() as connection:
            columns = [row[1] for row in connection.execute("PRAGMA table_info(items)")]
            step_030_hold_reason.STEP.run(connection, MigrationInputs())
            assert [row[1] for row in connection.execute("PRAGMA table_info(items)")] == columns and columns.count("hold_reason") == 1
