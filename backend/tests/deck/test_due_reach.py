"""The line of a due day: a tab's write that puts a task later than its work reaches, with nothing the row says to wait for, is refused, a task made
with no day gets the latest one, and a day already past the line is marked and told once. The clock starts on 2026-12-01, so a task of a working
day or less that can begin now may be due on 12-02."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from backend.deck.proposal import ProposalWords
from backend.deck.refused import Refused
from backend.deck.rules.due_reach import latest_due
from backend.deck.service import calendar_service, follow_service, item_service, proposal_service, read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import OPERATOR, Mark, State
from backend.tests.deck.builders import ESTIMATES, HUMAN, goal, project, tab, task

ALPHA = tab("alpha", "ses_alpha")


@pytest.fixture(autouse=True)
def _due_line_not_drawn() -> None:
    """The line is drawn here (the shared fixture of this name takes it away from the other tests)."""


NOW = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
NEAR = "2026-12-02"
FAR = "2026-12-09"
# a row the operator made holds its reason when a tab moves its day later than today (`rules/hold_reason.py`)
HELD = "The other side answers next week"


def row(**changes):
    return task(**{**ESTIMATES, "due": NEAR, **changes})


@pytest.mark.parametrize("item,needed,latest", [
    (row(), [], date(2026, 12, 2)),
    (row(estimate_hours=None), [], date(2026, 12, 2)),
    (row(estimate_hours=17.0), [], date(2026, 12, 4)),
    (row(), [row(due=FAR)], date(2026, 12, 10)),
    (row(), [row(due=FAR, state=State.DONE)], date(2026, 12, 2)),
    (row(), [row(due=None)], None),
    (row(), [None], None),
    (row(wait_until="2026-12-05T09:00:00+00:00"), [], date(2026, 12, 6)),
    (row(waiting_on="the vendor", next_check="2026-12-07"), [], date(2026, 12, 8)),
    (row(next_check="2026-12-07"), [], date(2026, 12, 2)),
    (row(waiting_on=OPERATOR), [], None),
    (row(due_follows="deadline:1"), [], None),
    (row(due_follows="event:abc"), [], None),
    (row(due_follows="operator"), [], None),
    (row(assignee=OPERATOR), [], None),
    (row(permanent_key="errands"), [], None),
    (row(source_name="list", source_id="1"), [], None),
    (row(state=State.PROVISIONAL), [], None),
    (row(state=State.SOMEDAY), [], None),
])
def test_the_latest_day_comes_from_when_the_work_can_begin_and_its_estimate(item, needed, latest) -> None:
    assert latest_due(item, needed, NOW) == latest


def test_a_day_that_follows_another_row_is_counted_from_its_due_day() -> None:
    assert latest_due(row(due_follows="after:9"), [], NOW, followed=row(due=FAR)) == date(2026, 12, 10)
    assert latest_due(row(due_follows="after:9"), [], NOW) is None


@pytest.fixture
def book(database) -> tuple[DeckDatabase, int]:
    """→ the notebook and the number of a project of `alpha` under a goal."""
    goal_id = item_service.create_item(database, HUMAN, goal()).id
    return database, item_service.create_item(database, HUMAN, project(parent_id=goal_id)).id


def made(database, project_id: int, writer=ALPHA, **changes) -> int:
    return item_service.create_item(database, writer, row(parent_id=project_id, **changes)).id


def codes(write) -> list[str]:
    with pytest.raises(Refused) as refused:
        write()
    return list(refused.value.codes)


def refused_day(latest: str) -> list[str]:
    return [f"due_beyond_work:{latest}"]


def test_a_later_day_with_nothing_to_wait_for_is_refused_and_nothing_is_written(book) -> None:
    database, project_id = book
    assert codes(lambda: made(database, project_id, due=FAR)) == refused_day(NEAR)
    item_id = made(database, project_id)
    assert codes(lambda: item_service.update_item(database, ALPHA, item_id, {"due": FAR})) == refused_day(NEAR)
    assert read_service.get_item(database, item_id).due == NEAR


def test_a_line_to_a_row_needed_first_lets_the_day_follow_it(book) -> None:
    database, project_id = book
    first = made(database, project_id, writer=HUMAN, due=FAR)
    item_id = made(database, project_id)
    result = item_service.update_item(database, ALPHA, item_id, {"due": "2026-12-10"}, depends=[first])
    assert result.item.due == "2026-12-10"
    assert codes(lambda: item_service.update_item(database, ALPHA, item_id, {"due": "2026-12-11"})) == refused_day("2026-12-10")
    assert item_service.make_item(database, ALPHA, row(parent_id=project_id, due="2026-12-10", no_depends=False), depends=[first]).created


def test_an_event_a_time_to_wait_for_and_someday_each_let_the_day_go_later(book) -> None:
    database, project_id = book
    event = calendar_service.add_deck_entry(database, title="review", starts_at="2026-12-09T10:00:00+09:00", ends_at="2026-12-09T11:00:00+09:00")
    fitted = made(database, project_id)
    assert item_service.update_item(database, ALPHA, fitted, {"due": FAR, "due_follows": f"event:{event.entry_id}"}).item.due == FAR

    timed = made(database, project_id, writer=HUMAN, wait_until="2026-12-08T09:00:00+00:00", state=State.WAITING)
    assert item_service.update_item(database, ALPHA, timed, {"due": FAR, "hold_reason": HELD}).item.due == FAR

    put_away = made(database, project_id)
    assert item_service.move_state(database, ALPHA, put_away, State.SOMEDAY).item.due is None


def test_a_day_moved_nearer_and_the_operator_s_writes_are_not_refused(book) -> None:
    database, project_id = book
    item_id = made(database, project_id, writer=HUMAN, due=FAR)
    assert item_service.update_item(database, ALPHA, item_id, {"due": "2026-12-07", "hold_reason": HELD}).item.due == "2026-12-07"
    assert item_service.update_item(database, HUMAN, item_id, {"due": "2026-12-15"}).item.due == "2026-12-15"
    said = ALPHA.with_operator_said("put it on the 16th")
    assert item_service.update_item(database, said, item_id, {"due": "2026-12-16", "hold_reason": HELD}).item.due == "2026-12-16"


def test_a_tab_cannot_say_by_itself_that_the_day_is_the_operator_s(book) -> None:
    database, project_id = book
    assert codes(lambda: made(database, project_id, due=FAR, due_follows="operator")) == refused_day(NEAR)
    item_id = made(database, project_id, writer=HUMAN, due="2026-12-05", due_follows="operator")
    assert codes(lambda: item_service.update_item(database, ALPHA, item_id, {"due": FAR, "hold_reason": HELD})) == refused_day(NEAR)


def test_a_day_already_past_above_is_not_given_to_a_new_task(database) -> None:
    goal_id = item_service.create_item(database, HUMAN, goal()).id
    project_id = item_service.create_item(database, HUMAN, project(parent_id=goal_id, start_planned="2026-11-01", due="2026-11-20")).id
    assert item_service.create_item(database, ALPHA, row(parent_id=project_id, due=None)).due == NEAR


def test_a_proposal_the_operator_confirms_is_not_refused(book) -> None:
    database, project_id = book
    words = ProposalWords("it is later", "Add the task", "The operator asked when.", "Nothing since.", "It is not there yet.", "It is due later.")
    item_id = item_service.make_item(database, ALPHA, row(parent_id=project_id, due=FAR, state=State.PROVISIONAL), proposal="later", words=words).item.id
    bundle, _ = proposal_service.live_proposals(database)[0]
    proposal_service.decide(database, HUMAN, bundle.id)
    confirmed = read_service.get_item(database, item_id)
    assert (confirmed.state, confirmed.due) == (State.TODO, FAR)


def test_a_task_made_with_no_day_gets_the_latest_one(book) -> None:
    database, project_id = book
    assert item_service.create_item(database, ALPHA, row(parent_id=project_id, due=None)).due == NEAR

    origin = made(database, project_id)
    needed = item_service.make_item(database, ALPHA, row(parent_id=None, due=None, estimate_hours=17.0), needed_by=origin)
    assert needed.item.due == NEAR  # the row it is made for is due before the line

    undated = made(database, project_id, writer=HUMAN, due=None, start_planned=None, state=State.SOMEDAY)
    assert codes(lambda: item_service.make_item(database, ALPHA, row(parent_id=project_id, due=None, no_depends=False),
                                                depends=[undated])) == ["missing_field:due"]


def test_the_day_given_goes_by_the_corrected_hours(book) -> None:
    database, project_id = book
    for _ in range(10):
        item_id = made(database, project_id, estimate_hours=17.0)
        item_service.record_actual(database, ALPHA, item_id, head_pct=0.5, children_pct=0.5, hours=1.0)
        item_service.start_item(database, ALPHA, item_id, "session")
        item_service.move_state(database, ALPHA, item_id, State.DONE, evidence="https://example.test/proof")
    given = item_service.create_item(database, ALPHA, row(parent_id=project_id, due=None, estimate_hours=17.0))
    assert given.estimate_hours < 8 and given.due == NEAR


def lines(database) -> dict[int, tuple[list[str], list[str]]]:
    """→ by row, the codes `mine` lists and the codes a notice carries."""
    off = follow_service.rows_off_the_rules(database)
    told = {found.item.id: list(found.codes) for found in follow_service.rows_to_tell(off)}
    return {found.item.id: (list(found.codes), told.get(found.item.id, [])) for found in off}


def test_a_day_past_the_line_is_marked_listed_with_the_day_and_told_once(book) -> None:
    database, project_id = book
    item_id = made(database, project_id, writer=HUMAN, due=FAR)
    assert Mark.DUE_BEYOND_WORK in read_service.marks_of_all(database)[item_id]
    listed, told = lines(database)[item_id]
    assert listed == [f"due_beyond_work:{NEAR}"] and told == ["due_beyond_work"]
    sent = [("alpha", line) for line in follow_service.untold_lines(follow_service.rows_to_tell(follow_service.rows_off_the_rules(database)), [])["alpha"]]
    assert follow_service.untold_lines(follow_service.rows_to_tell(follow_service.rows_off_the_rules(database)), sent) == {}


def test_a_line_that_came_nearer_as_a_row_was_finished_early_marks_without_a_notice(book) -> None:
    database, project_id = book
    first = made(database, project_id, writer=HUMAN, due=FAR)
    item_id = item_service.make_item(database, ALPHA, row(parent_id=project_id, due="2026-12-10", no_depends=False), depends=[first]).item.id
    assert item_id not in lines(database)
    item_service.move_state(database, HUMAN, first, State.DONE)
    assert lines(database)[item_id] == ([f"due_beyond_work:{NEAR}"], [])
