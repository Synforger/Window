"""The run in a book: a press marks the rows and names whom to tell, the end of a wait tells each row to start once, a stop takes the rows out and withdraws
what was still owed, and the patrol tells again once and then finds a row stuck. A tab cannot mark a row."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Iterator

import pytest

from backend.deck.notice import Notice
from backend.deck.refused import Refused
from backend.deck.rules import run_state
from backend.deck.sample.ticking_clock import TickingClock
from backend.deck.service import item_service, label_service, link_service, pending_notice_service, press_service, read_service, review_service, run_service
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.deck.vocabulary import OPERATOR, NoticeKind, State
from backend.tests.deck.builders import ACTUALS, ESTIMATES, HUMAN, asked_form, build_tree, tab, task

ALPHA_TIER = "agent_a:tiers/AP"
BETA_TIER = "agent_a:tiers/Beta"
ALPHA = tab(ALPHA_TIER, "ses_alpha")


class Clock(TickingClock):
    """The ticking clock, which a test also moves on by hand."""

    def __init__(self) -> None:
        super().__init__()
        self.ahead = timedelta()

    def __call__(self):
        return super().__call__() + self.ahead


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def book(clock) -> Iterator[tuple[DeckDatabase, int]]:
    """An empty book with a goal and a project. → the book and the project's id."""
    with DeckDatabase.open(MEMORY_PATH, clock=clock) as database:
        yield database, build_tree(database)["project"]


def made(database, project: int, assignee: str = ALPHA_TIER, needs: tuple[int, ...] = (), **fields) -> int:
    item_id = item_service.create_item(database, HUMAN, task(parent_id=project, assignee=assignee, **{**ESTIMATES, **ACTUALS, **fields})).id or 0
    for other in needs:
        link_service.add_link(database, HUMAN, item_id, "depends", other)
    return item_id


def nobody(tab_id: str) -> bool:
    return False


def press(database, item_ids, at_work=nobody) -> run_service.PutIn:
    return press_service.press(database, HUMAN, item_ids, at_work)


def patrol(database, at_work=nobody) -> run_service.Patrolled:
    """A look where the tabs `at_work` names are answering and nothing else was done lately."""
    return run_service.patrol(database, lambda tab_id: run_state.TabWork(working=at_work(tab_id)))


def patrol_seeing(database, **work) -> run_service.Patrolled:
    """A look where the tab `ses_alpha` is as `work` says."""
    return run_service.patrol(database, lambda tab_id: run_state.TabWork(**work) if tab_id == "ses_alpha" else run_state.TabWork())


def fields_of(database, item_id: int, at_work=nobody) -> dict:
    return run_service.screen_fields(database, [item_id], at_work)[item_id]


def run_of(database, item_id: int, at_work=nobody) -> dict:
    return fields_of(database, item_id, at_work)["run"]


def finish(database, item_id: int) -> tuple[Notice, ...]:
    item_service.move_state(database, ALPHA.with_operator_said("go"), item_id, State.DOING)
    return item_service.move_state(database, ALPHA, item_id, State.DONE, evidence="https://example.test/result").notices


def test_a_press_marks_the_rows_and_names_only_the_holders_of_rows_that_can_start(book) -> None:
    database, project = book
    first = made(database, project)
    second = made(database, project, BETA_TIER, needs=(first,))
    by_hand = made(database, project, OPERATOR)
    outside = made(database, project, state=State.WAITING, waiting_on="a supplier", wait_condition="their answer", next_check="2026-12-09")
    idea = made(database, project, state=State.SOMEDAY, due=None, start_planned=None)

    pressed = press(database, [first, second, by_hand, outside, idea, 9999])

    assert pressed.started == (first, second, by_hand, outside, idea)
    assert pressed.refused == ((9999, "not_found"),)
    assert pressed.calls == (run_service.Call(first, ALPHA_TIER), run_service.Call(outside, ALPHA_TIER), run_service.Call(idea, ALPHA_TIER))
    assert press(database, [first]).refused == ((first, "already_running"),)


def test_the_end_of_a_wait_tells_a_row_of_the_run_to_start_once_and_other_rows_not(book) -> None:
    database, project = book
    first = made(database, project)
    second = made(database, project, BETA_TIER, needs=(first,))
    plain = made(database, project, BETA_TIER, needs=(first,))
    press(database, [first, second, plain])
    # a row the operator took out of the run does not come back by itself
    run_service.stop(database, HUMAN, [plain])

    claimed = run_service.claim_starts(database, finish(database, first))

    starts = {notice.item_id: run_state.has_start_mark(notice) for notice in claimed}
    assert starts == {second: True, plain: False}
    # the same end of the same wait is not told twice, and the patrol has nothing left to tell
    again = [Notice(NoticeKind.UNBLOCKED, BETA_TIER, second, "task")]
    assert run_service.claim_starts(database, again) == []
    assert patrol(database).to_start == ()


def test_a_press_that_meets_the_end_of_a_wait_tells_the_row_once(book) -> None:
    database, project = book
    first = made(database, project)
    second = made(database, project, BETA_TIER, needs=(first,))
    # taken out of the run before, so the end of its wait does not put it in by itself
    press(database, [second])
    run_service.stop(database, HUMAN, [second])
    # the wait ends, the press comes before the notice of the end is kept
    notices = finish(database, first)
    pressed = press(database, [second])

    assert pressed.calls == (run_service.Call(second, BETA_TIER),)
    assert run_service.claim_starts(database, notices) == []


def test_a_wait_that_ends_again_is_told_again(book) -> None:
    database, project = book
    first = made(database, project)
    press(database, [first])
    asked = made(database, project, BETA_TIER)
    link_service.add_link(database, ALPHA, first, "depends", asked, hold_reason="It needs what the other one makes")
    item_service.move_state(database, tab(BETA_TIER).with_operator_said("go"), asked, State.DOING)
    notices = item_service.move_state(database, tab(BETA_TIER), asked, State.DONE, evidence="https://example.test/result").notices

    (notice,) = run_service.claim_starts(database, notices)

    assert (notice.item_id, run_state.has_start_mark(notice)) == (first, True)


def test_a_cancelled_wait_leaves_the_row_to_be_told_by_the_patrol(book) -> None:
    database, project = book
    first = made(database, project)
    second = made(database, project, BETA_TIER, needs=(first,))
    press(database, [second])
    # the row it needs first goes into the run and its holder is told
    assert patrol(database).to_start == (run_service.Call(first, ALPHA_TIER),)

    item_service.move_state(database, HUMAN, first, State.CANCELLED, reason="not needed")

    assert patrol(database).to_start == (run_service.Call(second, BETA_TIER),)
    assert patrol(database).to_start == ()


def test_a_row_that_came_to_wait_on_the_operator_is_told_nothing_until_the_answer(book, clock) -> None:
    database, project = book
    first = made(database, project)
    press(database, [first])
    asked = item_service.update_item(database, HUMAN, first, {"waiting_on": OPERATOR, "wait_condition": "which one?", "next_check": "2026-12-09"}).item
    assert asked.waiting_on == OPERATOR
    clock.ahead = run_state.NUDGE_AFTER * 3

    assert patrol(database) == run_service.Patrolled()
    answered = Notice(NoticeKind.ANSWERED, ALPHA_TIER, first, "A")
    assert run_service.claim_starts(database, [answered]) == [answered]

    item_service.update_item(database, HUMAN, first, {"waiting_on": None, "wait_condition": None})
    (notice,) = run_service.claim_starts(database, [answered])
    assert run_state.has_start_mark(notice)


def test_a_row_left_untaken_is_told_again_once_and_then_is_stuck(book, clock) -> None:
    database, project = book
    first = made(database, project)
    press(database, [first])
    assert patrol(database) == run_service.Patrolled()

    clock.ahead = run_state.NUDGE_AFTER + timedelta(minutes=1)
    assert patrol(database).to_nudge == (run_service.Call(first, ALPHA_TIER),)
    assert not run_of(database, first)["stuck"]
    assert patrol(database) == run_service.Patrolled()

    clock.ahead = run_state.NUDGE_AFTER * 2 + timedelta(minutes=5)
    assert patrol(database).stuck == (first,)
    assert run_of(database, first)["stuck"]
    assert patrol(database) == run_service.Patrolled()

    item_service.add_log_line(database, ALPHA, first, what="started reading")
    assert not run_of(database, first)["stuck"]


def test_a_row_with_a_line_of_its_work_is_not_told_again(book, clock) -> None:
    database, project = book
    first = made(database, project)
    press(database, [first])
    item_service.add_log_line(database, ALPHA, first, what="reading")
    clock.ahead = run_state.NUDGE_AFTER * 3

    assert patrol(database) == run_service.Patrolled()


def test_a_stop_takes_the_rows_out_and_names_who_must_hear_of_it(book) -> None:
    database, project = book
    begun = made(database, project)
    told = made(database, project, BETA_TIER)
    waiting = made(database, project, BETA_TIER, needs=(begun,))
    press(database, [begun, told, waiting])
    item_service.move_state(database, ALPHA.with_operator_said("go"), begun, State.DOING)

    found = run_service.stop(database, HUMAN, [begun, told, waiting, 9999])

    assert found.stopped == (begun, told, waiting)
    assert found.working == (run_service.Call(begun, ALPHA_TIER),)
    assert found.queued == (run_service.Call(told, BETA_TIER),)
    assert all(read_service.get_item(database, item_id).run_at is None for item_id in found.stopped)
    assert run_service.stop(database, HUMAN, [begun]).stopped == ()


def test_a_stop_withdraws_the_start_still_owed_and_writes_it_again_for_the_rows_still_run(book) -> None:
    database, project = book
    one, two = made(database, project), made(database, project)
    press(database, [one, two])
    pending_notice_service.keep_notices(database, [Notice(NoticeKind.RUN_START, ALPHA_TIER, one, run_state.numbers_detail([one, two]))])

    found = run_service.stop(database, HUMAN, [one])

    assert found.queued == ()
    assert found.replacements == (Notice(NoticeKind.RUN_START, ALPHA_TIER, two, str(two)),)
    assert pending_notice_service.owed_notices(database) == []


def test_a_press_withdraws_a_stop_still_owed_of_the_rows_it_runs_again(book) -> None:
    database, project = book
    one, two = made(database, project), made(database, project)
    pending_notice_service.keep_notices(database, [Notice(NoticeKind.RUN_STOP, ALPHA_TIER, one, run_state.stop_detail([one], [two]))])

    pressed = press(database, [one])

    assert pressed.replacements == (Notice(NoticeKind.RUN_STOP, ALPHA_TIER, two, run_state.stop_detail([], [two])),)
    assert pending_notice_service.owed_notices(database) == []


def test_a_done_row_of_the_run_is_news_the_operator_marks_seen(book) -> None:
    database, project = book
    first = made(database, project)
    press(database, [first])
    finish(database, first)

    field = run_of(database, first)
    assert [line.id for line in review_service.unseen_done(database)] == [field["done_event_id"]] and not field["seen"]
    assert review_service.mark_seen(database, HUMAN, [field["done_event_id"]]) == 1
    assert run_of(database, first)["seen"]
    assert review_service.unseen_done(database) == []


def test_only_the_run_writes_when_it_was_pressed(book) -> None:
    database, project = book
    first = made(database, project)
    for write in (lambda: item_service.update_item(database, ALPHA, first, {"run_at": "2026-12-01T00:00:00+00:00"}),
                  lambda: item_service.item_from_fields({"level": "task", "title": "t", "run_at": "x"}),
                  lambda: item_service.upsert_by_source(database, ALPHA, "list", "1", {"run_at": "x"})):
        with pytest.raises(Refused):
            write()


def test_a_press_tells_the_holder_of_a_waiting_row_that_names_no_row_and_nobody(book) -> None:
    database, project = book
    item = made(database, project, state=State.WAITING, wait_condition="the file arrives", next_check="2026-12-09")

    assert press(database, [item]).calls == (run_service.Call(item, ALPHA_TIER),)
    assert patrol(database).to_start == ()


def test_a_row_whose_label_and_day_alone_were_written_is_told_again_and_then_is_stuck(book, clock) -> None:
    database, project = book
    item = made(database, project)
    press(database, [item])
    item_service.update_item(database, ALPHA, item, {"due": "2026-12-20"})
    label_service.add_to_list(database, HUMAN, "later", "not now")
    label_service.add_label(database, HUMAN, item, "later")

    clock.ahead = run_state.NUDGE_AFTER
    assert patrol(database).to_nudge == (run_service.Call(item, ALPHA_TIER),)
    clock.ahead = run_state.NUDGE_AFTER * 2 + timedelta(minutes=1)
    assert patrol(database).stuck == (item,)


def begun(database, project: int) -> int:
    """A row of the run that the tab `ses_alpha` took up."""
    item = made(database, project)
    press(database, [item])
    item_service.start_item(database, ALPHA.with_operator_said("go"), item, "the-conversation")
    return item


def of_alpha(tab_id: str) -> bool:
    return tab_id == "ses_alpha"


class StillClock:
    """A clock that stands still until a test moves it."""

    def __init__(self) -> None:
        self.time = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.time


def test_a_row_being_worked_on_whose_conversation_stopped_is_told_again_then_stuck_and_pressed_again() -> None:
    clock = StillClock()
    with DeckDatabase.open(MEMORY_PATH, clock=clock) as database:
        item = begun(database, build_tree(database)["project"])

        clock.time += run_state.NUDGE_AFTER - timedelta(seconds=1)
        assert patrol(database) == run_service.Patrolled()
        clock.time += timedelta(seconds=1)
        assert patrol(database).to_nudge == (run_service.Call(item, ALPHA_TIER),)
        assert fields_of(database, item)["in_hand"]
        assert press(database, [item]).refused == ((item, "already_running"),)
        clock.time += run_state.NUDGE_AFTER - timedelta(seconds=1)
        assert patrol(database) == run_service.Patrolled()
        clock.time += timedelta(seconds=1)
        assert patrol(database).stuck == (item,)
        assert run_of(database, item)["stuck"] and not fields_of(database, item)["in_hand"]

        pressed = press(database, [item])

        assert (pressed.started, pressed.calls) == ((item,), (run_service.Call(item, ALPHA_TIER),))
        assert not run_of(database, item)["stuck"] and fields_of(database, item)["in_hand"]


def test_a_row_being_worked_on_is_not_stuck_while_its_conversation_is_at_work_and_starts_over_after(book, clock) -> None:
    database, project = book
    item = begun(database, project)
    clock.ahead = run_state.NUDGE_AFTER * 3
    assert patrol(database, of_alpha) == run_service.Patrolled()
    assert not run_of(database, item, of_alpha)["stuck"]

    assert patrol(database).to_nudge == (run_service.Call(item, ALPHA_TIER),)
    clock.ahead = run_state.NUDGE_AFTER * 4 + timedelta(minutes=1)
    assert patrol(database).stuck == (item,)
    assert not run_of(database, item, of_alpha)["stuck"] and fields_of(database, item, of_alpha)["in_hand"]
    assert press(database, [item], of_alpha).refused == ((item, "already_running"),)

    # a look finds the conversation at work: what was told is forgotten, and a stop counts from there
    assert patrol(database, of_alpha) == run_service.Patrolled()
    assert not run_of(database, item)["stuck"]
    assert patrol(database) == run_service.Patrolled()
    clock.ahead = run_state.NUDGE_AFTER * 5 + timedelta(minutes=2)
    assert patrol(database).to_nudge == (run_service.Call(item, ALPHA_TIER),)


def test_a_piece_of_work_on_a_row_being_worked_on_counts_again_from_there(book, clock) -> None:
    database, project = book
    item = begun(database, project)
    clock.ahead = run_state.NUDGE_AFTER
    assert patrol(database).to_nudge == (run_service.Call(item, ALPHA_TIER),)

    item_service.add_log_line(database, ALPHA, item, what="half done")

    assert patrol(database) == run_service.Patrolled()
    clock.ahead = run_state.NUDGE_AFTER * 2 + timedelta(minutes=1)
    assert patrol(database).to_nudge == (run_service.Call(item, ALPHA_TIER),)


def test_a_press_takes_a_row_worked_on_outside_the_run_only_once_nobody_has_it(book, clock) -> None:
    database, project = book
    item = made(database, project)
    # the operator took it out of the run, so taking it up does not put it back
    press(database, [item])
    run_service.stop(database, HUMAN, [item])
    item_service.start_item(database, ALPHA.with_operator_said("go"), item, "the-conversation")
    assert read_service.get_item(database, item).run_at is None

    assert press(database, [item]).refused == ((item, "not_runnable:doing"),)
    assert fields_of(database, item) == {"run": None, "in_hand": True}
    clock.ahead = run_state.NUDGE_AFTER * 2
    assert press(database, [item], of_alpha).refused == ((item, "not_runnable:doing"),)
    assert fields_of(database, item)["in_hand"] is False

    pressed = press(database, [item])

    assert (pressed.started, pressed.calls) == ((item,), (run_service.Call(item, ALPHA_TIER),))
    assert patrol(database) == run_service.Patrolled()


def test_a_row_its_holder_took_up_cannot_be_put_into_waiting_by_it(book) -> None:
    database, project = book
    item = made(database, project)
    item_service.start_item(database, ALPHA.with_operator_said("go"), item, "the-conversation")
    assert read_service.get_item(database, item).run_at is not None
    with pytest.raises(Refused) as refused:
        item_service.move_state(database, ALPHA, item, State.WAITING,
                                changes={"wait_condition": "the file arrives", "next_check": "2026-12-09", "hold_reason": "The file is not here yet"})

    assert list(refused.value.codes) == ["run_row_cannot_wait"] and read_service.get_item(database, item).state is State.DOING


def test_a_tab_that_stopped_after_a_long_piece_of_work_is_not_told_again_before_twenty_quiet_minutes(book, clock) -> None:
    database, project = book
    item = begun(database, project)
    clock.ahead = run_state.NUDGE_AFTER * 6

    assert patrol_seeing(database, recent=True) == run_service.Patrolled()
    assert patrol_seeing(database).to_nudge == (run_service.Call(item, ALPHA_TIER),)


def test_a_tab_at_work_is_told_of_a_row_only_once_nothing_was_written_on_it_for_two_hours(book, clock) -> None:
    database, project = book
    item = begun(database, project)

    for passed in range(1, 6):
        clock.ahead = run_state.NUDGE_AFTER * passed
        assert patrol_seeing(database, working=True) == run_service.Patrolled()
    clock.ahead = run_state.NUDGE_AFTER * 7
    assert patrol_seeing(database, working=True) == run_service.Patrolled(to_nudge=(run_service.Call(item, ALPHA_TIER),))
    assert patrol_seeing(database, working=True) == run_service.Patrolled()
    assert not run_of(database, item)["stuck"]


def test_a_tab_that_only_replied_to_being_told_again_leaves_the_row_stuck(book, clock) -> None:
    database, project = book
    item = begun(database, project)
    clock.ahead = run_state.NUDGE_AFTER
    assert patrol_seeing(database).to_nudge == (run_service.Call(item, ALPHA_TIER),)

    clock.ahead = run_state.NUDGE_AFTER * 2 + timedelta(minutes=1)

    assert patrol_seeing(database, recent=True).stuck == (item,)


def test_a_tab_that_started_to_work_after_being_told_again_does_not_leave_the_row_stuck(book, clock) -> None:
    database, project = book
    item = begun(database, project)
    clock.ahead = run_state.NUDGE_AFTER
    assert patrol_seeing(database).to_nudge == (run_service.Call(item, ALPHA_TIER),)

    clock.ahead = run_state.NUDGE_AFTER * 2 + timedelta(minutes=1)

    assert patrol_seeing(database, working=True, recent=True) == run_service.Patrolled()
    assert not run_of(database, item)["stuck"]


def test_the_tabs_are_read_with_the_book_free_and_only_for_rows_a_look_could_write_on(book, clock) -> None:
    database, project = book
    left = begun(database, project)
    fresh = made(database, project, BETA_TIER)
    press(database, [fresh])
    item_service.start_item(database, tab(BETA_TIER, "ses_beta").with_operator_said("go"), fresh, "another-conversation")
    clock.ahead = run_state.NUDGE_AFTER
    item_service.add_log_line(database, tab(BETA_TIER, "ses_beta"), fresh, what="half done")
    read: list[str] = []
    meanwhile = [made(database, project)]

    def look(tab_id: str) -> run_state.TabWork:
        read.append(tab_id)
        # a write from another thread gets through only while the patrol holds neither a read nor a transaction
        writer = threading.Thread(target=item_service.add_log_line, args=(database, ALPHA, meanwhile[0]), kwargs={"what": "x"}, daemon=True)
        writer.start()
        writer.join(timeout=5)
        assert not writer.is_alive()
        return run_state.TabWork()

    assert run_service.patrol(database, look).to_nudge == (run_service.Call(left, ALPHA_TIER),)
    assert "ses_alpha" in read and "ses_beta" not in read

    # a row written on while its tabs were read is left to the next look
    clock.ahead = run_state.NUDGE_AFTER * 2 + timedelta(minutes=1)
    meanwhile[0] = left
    assert run_service.patrol(database, look).stuck == ()
