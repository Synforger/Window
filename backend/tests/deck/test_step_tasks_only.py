"""The step that makes a request a task (`migration_steps/step_027_tasks_only.py`), on a book written under the old words: the requests (open, done, cancelled,
hidden, done with no proof, for the operator), a task with no due day, a parent and a request that a line already joins, two that would close a loop, a row
in review and a proposal that goes back to review. Nothing is lost and no number, record or state changes (but `review` becomes `doing`), every row is read,
and running it again changes nothing."""
from __future__ import annotations

import json
import sqlite3

from backend.deck.service import read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.store.migration_list import MIGRATIONS
from backend.deck.store.migration_steps import step_027_tasks_only as step
from backend.deck.vocabulary import Level, LinkKind, State

STEP_NUMBER = 27
THEN = "2026-12-01T00:00:00+09:00"
PROJECT, WAITING_TASK, DOING_TASK, UNDATED_TASK, REVIEWED_TASK = 1, 2, 3, 4, 5
OPEN_REQUEST, DONE_REQUEST, UNPROVED_REQUEST, CANCELLED_REQUEST, HIDDEN_REQUEST = 11, 12, 13, 14, 15
OPERATOR_REQUEST, JOINED_REQUEST, LOOPED_REQUEST, OTHER_REQUEST = 16, 17, 18, 19


def old_book(tmp_path) -> str:
    """A file as it was before the step, holding every shape the step meets."""
    path = str(tmp_path / "deck.sqlite")
    DeckDatabase.open(path, migrations_to_take=MIGRATIONS[:STEP_NUMBER - 1]).close()
    connection = sqlite3.connect(path)

    def row(item_id: int, level: str, parent: int | None, state: str, **more) -> None:
        values = {"id": item_id, "level": level, "parent_id": parent, "title": f"row {item_id}", "state": state, "position": item_id,
                  "created_at": THEN, "updated_at": THEN, "assignee": "agent_a:tiers/X", **more}
        connection.execute(f"INSERT INTO items ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})", list(values.values()))

    row(PROJECT, "project", None, "doing", owner="agent_a:tiers/X", assignee=None)
    row(WAITING_TASK, "task", PROJECT, "waiting", due="2026-12-20", estimate_hours=3.0, wait_condition="the parts")
    row(DOING_TASK, "task", PROJECT, "doing", due="2026-12-21", estimate_hours=5.0)
    row(UNDATED_TASK, "task", None, "todo")
    row(REVIEWED_TASK, "task", PROJECT, "review", reviewer="operator", review_note="look /tmp/x")
    row(OPEN_REQUEST, "subtask", WAITING_TASK, "todo", estimate_hours=1.0, due="2026-12-10")
    row(DONE_REQUEST, "subtask", WAITING_TASK, "done", done_evidence="commit abc", estimate_hours=2.0)
    row(UNPROVED_REQUEST, "subtask", DOING_TASK, "done")
    row(CANCELLED_REQUEST, "subtask", DOING_TASK, "cancelled", cancel_reason="not needed")
    row(HIDDEN_REQUEST, "subtask", DOING_TASK, "todo", hidden_at=THEN)
    row(OPERATOR_REQUEST, "subtask", UNDATED_TASK, "todo", assignee="operator", counterpart_tab="tab-x")
    row(JOINED_REQUEST, "subtask", DOING_TASK, "todo")
    row(LOOPED_REQUEST, "subtask", WAITING_TASK, "todo")
    row(OTHER_REQUEST, "subtask", DOING_TASK, "review", reviewer="operator")
    for kind, item_id, other_id in (("depends", DOING_TASK, JOINED_REQUEST), ("depends", LOOPED_REQUEST, WAITING_TASK)):
        connection.execute("INSERT INTO links (kind, item_id, other_id, external_db, created_at) VALUES (?, ?, ?, NULL, ?)", (kind, item_id, other_id, THEN))
    for item_id in (PROJECT, WAITING_TASK, OPEN_REQUEST, DONE_REQUEST, REVIEWED_TASK):
        connection.execute("INSERT INTO events (item_id, at, writer_kind, writer_id, kind, payload) VALUES (?, ?, 'tab', 'tab-x', 'created', ?)",
                           (item_id, THEN, json.dumps({"title": f"row {item_id}"})))
    connection.execute("INSERT INTO proposals (id, name, tab, created_at) VALUES (1, 'back', 'tab-x', ?)", (THEN,))
    connection.execute("INSERT INTO proposal_entries (proposal_id, kind, item_id, changes, created_at) VALUES (1, 'add', ?, ?, ?)",
                       (DOING_TASK, json.dumps({"back_to": "review"}), THEN))
    connection.commit()
    connection.close()
    return path


def rows_of(path: str, table: str) -> list[dict]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    found = [dict(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY id")]
    connection.close()
    return found


def moved_book(tmp_path) -> tuple[str, dict[int, dict], list[dict]]:
    """The old book taken to the newest version. → its path, its rows and its record as they were before."""
    path = old_book(tmp_path)
    items, events = {row["id"]: row for row in rows_of(path, "items")}, rows_of(path, "events")
    DeckDatabase.open(path).close()
    return path, items, events


def test_no_row_no_number_no_record_and_no_state_is_lost_but_review_becomes_doing(tmp_path) -> None:
    path, before, events = moved_book(tmp_path)
    after = {row["id"]: row for row in rows_of(path, "items")}
    assert set(after) == set(before)
    assert rows_of(path, "events") == events
    for item_id, row in after.items():
        assert row["state"] == ("doing" if before[item_id]["state"] == "review" else before[item_id]["state"])
        assert (row["title"], row["assignee"], row["counterpart_tab"], row["hidden_at"], row["cancel_reason"]) == tuple(
            before[item_id][name] for name in ("title", "assignee", "counterpart_tab", "hidden_at", "cancel_reason"))


def test_every_request_is_a_task_beside_the_task_it_was_under(tmp_path) -> None:
    path, before, _ = moved_book(tmp_path)
    after = {row["id"]: row for row in rows_of(path, "items")}
    assert not [row for row in after.values() if row["level"] == "subtask" or row["state"] == "review"]
    for item_id, row in before.items():
        if row["level"] == "subtask":
            assert (after[item_id]["level"], after[item_id]["parent_id"]) == ("task", before[row["parent_id"]]["parent_id"])
    positions = [(row["parent_id"], row["position"]) for row in after.values()]
    assert len(positions) == len(set(positions))


def test_an_open_request_of_a_waiting_task_is_what_it_needs_first_and_every_other_is_related(tmp_path) -> None:
    path, _, _ = moved_book(tmp_path)
    lines = {(row["kind"], row["item_id"], row["other_id"]) for row in rows_of(path, "links")}
    assert lines == {
        ("depends", WAITING_TASK, OPEN_REQUEST), ("related", WAITING_TASK, DONE_REQUEST),
        ("related", DOING_TASK, UNPROVED_REQUEST), ("related", DOING_TASK, CANCELLED_REQUEST), ("related", DOING_TASK, HIDDEN_REQUEST),
        ("related", UNDATED_TASK, OPERATOR_REQUEST), ("depends", DOING_TASK, JOINED_REQUEST),
        ("depends", LOOPED_REQUEST, WAITING_TASK), ("related", DOING_TASK, OTHER_REQUEST),
    }, "a line that was there is kept, and none is drawn that would close a loop"


def test_a_request_done_with_no_proof_is_given_a_line_and_the_sum_of_the_requests_is_not_counted_twice(tmp_path) -> None:
    path, _, _ = moved_book(tmp_path)
    after = {row["id"]: row for row in rows_of(path, "items")}
    assert after[UNPROVED_REQUEST]["done_evidence"] == step.NO_PROOF_LINE and after[DONE_REQUEST]["done_evidence"] == "commit abc"
    assert after[WAITING_TASK]["estimate_hours"] is None and after[DOING_TASK]["estimate_hours"] == 5.0
    assert (after[OPEN_REQUEST]["estimate_hours"], after[DONE_REQUEST]["estimate_hours"]) == (1.0, 2.0)


def test_every_row_of_the_moved_book_is_read_and_a_proposal_goes_back_to_doing(tmp_path) -> None:
    path, _, _ = moved_book(tmp_path)
    (entry,) = rows_of(path, "proposal_entries")
    assert json.loads(entry["changes"]) == {"back_to": "doing"}
    database = DeckDatabase.open(path)
    try:
        items = {item.id: item for item in read_service.list_items(database)}
        assert HIDDEN_REQUEST not in items and {item.level for item in items.values()} == {Level.PROJECT, Level.TASK}
        assert items[REVIEWED_TASK].state is State.DOING and items[OPERATOR_REQUEST].is_operators_task
        assert {link.kind for link in read_service.list_links(database)} == {LinkKind.DEPENDS, LinkKind.RELATED}
        assert [event.payload for event in read_service.events_of(database, OPEN_REQUEST)] == [{"title": f"row {OPEN_REQUEST}"}]
    finally:
        database.close()


def test_running_the_step_again_changes_nothing(tmp_path) -> None:
    path, _, _ = moved_book(tmp_path)
    before = {table: rows_of(path, table) for table in ("items", "links", "events", "proposal_entries")}
    connection = sqlite3.connect(path)
    step.STEP.run(connection, None)
    connection.commit()
    connection.close()
    assert {table: rows_of(path, table) for table in before} == before
