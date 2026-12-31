"""What the run of the operator's is worked out from: why a row is refused, which rows can start, and the words a row's `run` field says."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.deck.event import Event
from backend.deck.link import Link
from backend.deck.rules import run_state
from backend.deck.vocabulary import EventKind, LinkKind, State, WriterKind
from backend.tests.deck.builders import task

TIER = "agent_a:tiers/AP"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def row(item_id: int = 7, **changes):
    return task(**{"id": item_id, "assignee": TIER, **changes})


def needs(item_id: int, other_id: int | None, external_db: str | None = None) -> Link:
    return Link(LinkKind.DEPENDS, item_id, other_id, external_db)


def done_line(line_id: int, at: datetime, writer: WriterKind = WriterKind.TAB) -> Event:
    return Event(line_id, 7, at.isoformat(), writer, "ses_a", EventKind.STATE_CHANGED, {"from": "doing", "to": "done"})


def test_a_row_is_refused_by_why_it_cannot_be_run() -> None:
    assert run_state.refusal(row(), []) is None
    assert run_state.refusal(row(state=State.WAITING), []) is None
    assert run_state.refusal(row(run_at="2026-12-01T00:00:00+00:00"), []) == "already_running"
    for state in (State.PROVISIONAL, State.SOMEDAY, State.DOING, State.DONE, State.CANCELLED):
        assert run_state.refusal(row(state=state), []) == f"not_runnable:{state.value}"
    assert run_state.refusal(row(), [needs(7, None, "company.sqlite")]) == "not_runnable:other_book"


def test_a_row_is_ready_when_every_row_it_needs_is_over_and_nothing_else_holds_it() -> None:
    running = row(run_at="x")
    before = {1: row(1, state=State.DONE), 2: row(2, state=State.CANCELLED), 3: row(3)}
    assert run_state.ready(running, [needs(7, 1), needs(7, 2)], before)
    assert not run_state.ready(running, [needs(7, 1), needs(7, 3)], before)
    assert not run_state.ready(row(), [], before)
    assert not run_state.ready(row(run_at="x", waiting_on="operator", state=State.WAITING), [], before)
    assert not run_state.ready(row(run_at="x", assignee="operator"), [], before)
    # a wait on a person or an event, against a wait whose rows are over
    assert run_state.ready(row(run_at="x", state=State.WAITING), [], before)
    assert run_state.ready(row(run_at="x", state=State.WAITING), [needs(7, 1)], before)


def test_the_run_field_of_a_done_row_names_the_line_to_mark_seen() -> None:
    finished = row(run_at="2026-12-01T00:00:00+00:00", state=State.DONE)
    field = run_state.run_field(finished, [done_line(9, NOW)], set(), NOW, is_stuck=False)
    assert field == {"at": finished.run_at, "done_event_id": 9, "seen": False, "stuck": False, "blocker": None, "stop": None}
    assert run_state.run_field(finished, [done_line(9, NOW)], {9}, NOW, is_stuck=False)["seen"]
    assert run_state.run_field(finished, [done_line(9, NOW)], set(), NOW + timedelta(days=15), is_stuck=False)["seen"]
    by_operator = run_state.run_field(finished, [done_line(9, NOW, WriterKind.HUMAN)], set(), NOW, is_stuck=False)
    assert (by_operator["done_event_id"], by_operator["seen"]) == (None, True)
    assert run_state.run_field(row(), [], set(), NOW, is_stuck=False) is None
    assert run_state.run_field(row(run_at="x", state=State.CANCELLED), [], set(), NOW, is_stuck=False) is None
