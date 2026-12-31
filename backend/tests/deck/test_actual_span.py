"""The stretches a row's actuals are counted from, the share of each that is the row's, and the hours of work a conversation
shows."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.deck.event import Event
from backend.deck.rules.actual_span import WorkSpan, child_share, in_time_order, is_head_time, work_spans, worked_hours, worked_stretches
from backend.deck.rules.tab_hands import InHand, done_moments, in_hand
from backend.deck.vocabulary import EventKind, WriterKind

T0 = datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc)


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def minute(moment: datetime) -> int:
    return int((moment - T0).total_seconds() // 60)


def line(number: int, item_id: int, minutes: int, tab: str, kind: EventKind, payload: dict) -> Event:
    return Event(number, item_id, at(minutes).isoformat(), WriterKind.TAB, tab, kind, payload)


class Lines:
    """The lines of a record, written one after another."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    def start(self, minutes: int, item_id: int, tab: str = "tab-a") -> Lines:
        self.events.append(line(len(self.events) + 1, item_id, minutes, tab, EventKind.STARTED, {"session_id": tab}))
        return self

    def move(self, minutes: int, item_id: int, to: str) -> Lines:
        self.events.append(line(len(self.events) + 1, item_id, minutes, "tab-z", EventKind.STATE_CHANGED, {"to": to}))
        return self

    def held(self) -> list[InHand]:
        return in_hand(self.events)


def spans(lines: Lines, item_id: int, done_minutes: int) -> list[tuple[str, int, int, float]]:
    return [(span.tab, minute(span.start), minute(span.end), round(span.share, 4))
            for span in work_spans(lines.held(), item_id, at(done_minutes))]


def test_a_tab_holds_a_row_from_its_take_up_until_the_row_is_let_go() -> None:
    for state in ("done", "cancelled", "someday", "todo"):
        held = Lines().start(0, 1).move(10, 1, state).held()
        assert [(minute(one.start), minute(one.end)) for one in held] == [(0, 10)], state
    held = Lines().start(0, 1).move(10, 1, "doing").start(20, 1).held()  # nothing lets it go
    assert [(minute(one.start), one.end) for one in held] == [(0, None)]


def test_a_row_that_waited_goes_back_to_the_tab_that_took_it_up_once_it_is_doing_again() -> None:
    def held(lines: Lines) -> list[tuple[str, int, int | None]]:
        return [(one.tab, minute(one.start), None if one.end is None else minute(one.end)) for one in lines.held()]

    assert held(Lines().start(0, 1).move(10, 1, "waiting").move(20, 1, "doing")) == [("tab-a", 0, 10), ("tab-a", 10, 20), ("tab-a", 20, None)]
    gone = [("tab-a", 0, 10), ("tab-a", 10, 15)]
    assert held(Lines().start(0, 1).move(10, 1, "waiting").move(15, 1, "todo")) == gone
    assert held(Lines().start(0, 1).move(10, 1, "waiting").move(15, 1, "todo").move(20, 1, "doing")) == [*gone, ("tab-a", 20, None)]
    assert held(Lines().start(0, 1).move(10, 1, "waiting").move(15, 1, "done").move(20, 1, "doing")) == gone
    assert held(Lines().start(0, 1).move(10, 1, "todo").move(20, 1, "doing")) == [("tab-a", 0, 10)]


def test_a_tab_with_nothing_in_hand_works_the_row_it_last_set_waiting() -> None:
    assert spans(Lines().start(0, 1).move(10, 1, "waiting"), 1, 50) == [("tab-a", 0, 50, 1.0)]
    beside = Lines().start(0, 1).start(0, 2).move(10, 1, "waiting")
    assert spans(beside, 1, 50) == [("tab-a", 0, 10, 0.5)]  # the other row is in hand: the waiting one takes nothing
    beside.move(20, 2, "done")
    assert spans(beside, 1, 50) == [("tab-a", 0, 10, 0.5), ("tab-a", 20, 50, 1.0)]
    for state in ("done", "cancelled", "someday", "todo"):
        assert spans(Lines().start(0, 1).move(10, 1, "waiting").move(20, 1, state), 1, 50) == [("tab-a", 0, 20, 1.0)], state
    another = Lines().start(0, 1).move(10, 1, "waiting").start(20, 2).move(30, 2, "done")
    assert spans(another, 1, 50) == [("tab-a", 0, 20, 1.0)]


def test_the_row_a_tab_set_waiting_stays_with_it_though_another_tab_takes_the_row_up() -> None:
    lines = Lines().start(0, 1, "tab-a").move(10, 1, "waiting").move(20, 1, "doing").start(20, 1, "tab-b")
    assert spans(lines, 1, 50) == [("tab-a", 0, 50, 1.0), ("tab-b", 20, 50, 1.0)]


def test_a_child_with_no_rows_gives_the_part_of_a_row_that_is_done_to_the_ones_left() -> None:
    lines = Lines().start(0, 1).start(0, 2).start(0, 3).move(20, 2, "done").move(30, 3, "waiting")
    first = work_spans(lines.held(), 1, at(60), done=done_moments(lines.events))[0]
    assert (first.hands, [minute(moment) for moment in first.others_done]) == (3, [20])
    assert [round(child_share(first, at(moment)), 4) for moment in (19, 20, 59)] == [0.3333, 0.5, 0.5]


def test_a_row_another_tab_takes_up_leaves_the_hand_of_the_first() -> None:
    held = Lines().start(0, 1, "tab-a").start(30, 1, "tab-b").held()
    assert [(one.tab, minute(one.start), None if one.end is None else minute(one.end)) for one in held] == [("tab-a", 0, 30), ("tab-b", 30, None)]


def test_the_lines_of_one_tab_under_two_names_are_one_tab_and_a_line_with_no_time_is_left_out() -> None:
    lines = Lines().start(0, 1, "here:tab-a").start(5, 1, "tab-a")
    lines.events.append(Event(9, 2, "not a time", WriterKind.TAB, "tab-a", EventKind.STARTED, {}))
    held = in_hand(lines.events, lambda tab: tab.removeprefix("here:"))
    assert [(one.item_id, one.tab) for one in held] == [(1, "tab-a")]


def test_one_row_of_one_tab_is_counted_whole_from_its_start_to_its_done() -> None:
    assert spans(Lines().start(0, 1), 1, 50) == [("tab-a", 0, 50, 1.0)]


def test_two_rows_in_the_hand_of_one_tab_share_its_work_equally_for_as_long_as_both_are_there() -> None:
    lines = Lines().start(0, 1).start(20, 2).move(50, 2, "done")
    assert spans(lines, 1, 80) == [("tab-a", 0, 20, 1.0), ("tab-a", 20, 50, 0.5), ("tab-a", 50, 80, 1.0)]
    assert spans(Lines().start(0, 1).start(20, 2), 2, 50) == [("tab-a", 20, 50, 0.5)]


def test_rows_taken_up_at_the_same_moment_each_hold_a_third() -> None:
    lines = Lines().start(0, 1).start(0, 2).start(0, 3)
    assert [spans(lines, row, 60) for row in (1, 2, 3)] == [[("tab-a", 0, 60, 0.3333)]] * 3
    assert spans(Lines().start(0, 1, "tab-a").start(0, 2, "tab-b"), 1, 50) == [("tab-a", 0, 50, 1.0)]


def test_a_later_line_does_not_change_how_an_earlier_stretch_was_shared() -> None:
    lines = Lines().start(0, 1).start(10, 2)
    before = spans(lines, 1, 30)
    lines.move(40, 2, "waiting").start(45, 3).move(60, 1, "done")
    assert spans(lines, 1, 30) == before == [("tab-a", 0, 10, 1.0), ("tab-a", 10, 30, 0.5)]


def test_a_row_let_go_of_is_counted_again_from_the_next_take_up_and_a_start_after_the_done_is_left_out() -> None:
    lines = Lines().start(0, 1).move(10, 1, "todo").start(25, 1)
    assert spans(lines, 1, 40) == [("tab-a", 0, 10, 1.0), ("tab-a", 25, 40, 1.0)]
    assert spans(Lines().start(60, 1), 1, 40) == []
    assert spans(Lines().start(0, 2), 1, 40) == []


def test_a_stretch_says_the_row_the_time_it_was_taken_up_and_the_done_its_children_are_counted_to() -> None:
    lines = Lines().start(0, 1).start(10, 2).start(25, 1, "tab-b")
    found = work_spans(lines.held(), 1, at(40), "personal#1")
    assert [(span.tab, span.since, span.end, span.children_end, span.row) for span in found] == [
        ("tab-a", at(0), at(10), at(40), "personal#1"), ("tab-a", at(0), at(25), at(40), "personal#1"),
        ("tab-b", at(25), at(40), at(40), "personal#1")]


def test_the_time_a_tab_works_the_row_as_its_head_is_known_from_the_stretches_of_the_row() -> None:
    spans_of_row = work_spans(Lines().start(0, 1, "tab-a").start(30, 1, "tab-b").held(), 1, at(50))
    assert is_head_time("tab-b", at(30), spans_of_row) and is_head_time("tab-b", at(49), spans_of_row)
    assert not is_head_time("tab-b", at(29), spans_of_row) and not is_head_time("tab-b", at(50), spans_of_row)
    assert not is_head_time("tab-c", at(40), spans_of_row)


def test_the_time_before_the_first_answer_of_a_stretch_is_counted_from_the_answer_before_since_the_take_up() -> None:
    whole = WorkSpan("tab-a", at(0), at(30), at(30), since=at(0))
    cut = [WorkSpan("tab-a", at(0), at(10), at(30), since=at(0)), WorkSpan("tab-a", at(10), at(30), at(30), since=at(0))]
    times = in_time_order([at(4), at(8), at(14), at(18)])
    assert sum(worked_hours(times, span) for span in cut) == worked_hours(times, whole) == 18 / 60


def test_the_hours_are_the_time_between_the_answers_with_a_long_gap_counted_for_ten_minutes() -> None:
    span = WorkSpan("tab-a", at(0), at(120), at(120))
    assert worked_hours(in_time_order([at(3), at(6), at(9)]), span) == 9 / 60
    assert worked_hours(in_time_order([at(3), at(60)]), span) == (3 + 10) / 60
    assert worked_hours(in_time_order([at(100)]), span) == 10 / 60
    assert worked_hours(in_time_order([]), span) == 0.0


def test_only_the_answers_inside_the_stretch_are_counted_and_their_order_does_not_matter() -> None:
    span = WorkSpan("tab-a", at(10), at(30), at(30))
    assert worked_hours(in_time_order([at(-5), at(15), at(12), at(30), at(31)]), span) == (2 + 3) / 60


def test_a_stretch_takes_the_answer_at_its_start_and_leaves_the_one_at_its_end() -> None:
    span = WorkSpan("a", at(10), at(20), at(20))
    times = in_time_order([at(20), at(19), at(10), at(9)])
    assert worked_stretches(times, span) == [(2, 0.0), (1, 9 * 60.0)]
