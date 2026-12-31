"""Which stretches of which conversations a row's actuals are counted from, and how many hours of work a conversation shows.
A row is taken up by a `started` line of its record (the tab that wrote it and the time). A stretch runs from such a line to the
done, cut where the same tab took up another row, or the same row was taken up again by any tab, so that two rows worked by one tab
share its cost and the stretches never overlap. That cut is for the head's cost and the hours: a child tab opened in a stretch is
work of that row, so what it uses is counted on to the done (`WorkSpan.children_end`). The unit is the tab, not one conversation: a tab changes its conversation at a
rollover, so a row may be taken up in one conversation and done in the next. The hours are the time between the answers of the
tab in the stretch, a long gap counting for no more than `ACTIVE_GAP_MAX_MINUTES`.
Pure. Used by `doors/actual_fill.py` and `doors/actual_peer.py`.
"""
from __future__ import annotations

from datetime import datetime
from typing import NamedTuple, Sequence

from backend.deck.event import Event
from backend.deck.rules.dates import parse_time
from backend.deck.rules.thresholds import ACTIVE_GAP_MAX_MINUTES
from backend.deck.vocabulary import EventKind

SECONDS_PER_HOUR = 3600.0
SECONDS_PER_MINUTE = 60.0


class StartPoint(NamedTuple):
    """A row was taken up by `tab` at `at`."""

    at: datetime
    item_id: int
    tab: str


class WorkSpan(NamedTuple):
    """The stretch `start` to `end` of the work of `tab`, counted for one row. The child tabs opened in it are counted up to
    `children_end`, which the next row taken up by `tab` does not cut."""

    tab: str
    start: datetime
    end: datetime
    children_end: datetime


def start_points(events: Sequence[Event]) -> list[StartPoint]:
    """The `started` lines of `events` that have a time, in the order of their times."""
    found = []
    for event in events:
        at = parse_time(event.at)
        if event.kind is EventKind.STARTED and at is not None:
            found.append(StartPoint(at, event.item_id, event.writer_id))
    return sorted(found, key=lambda point: (point.at, point.item_id))


def work_spans(starts: Sequence[StartPoint], item_id: int, done_at: datetime) -> list[WorkSpan]:
    """The stretches counted for the row `item_id` done at `done_at`: one from each of its `started` lines, ended by the next
    line (of any row) of the same tab or the next line of the same row (of any tab), at the latest by the done. Lines of the
    same moment follow each other by the number of their row, so the work of a tab that took several rows up at once is
    counted for the last of them; the others keep a stretch with no length, which counts as 0."""
    ordered = sorted(starts, key=lambda point: (point.at, point.item_id))
    spans = []
    for place, point in enumerate(ordered):
        if point.item_id != item_id or point.at >= done_at:
            continue
        following = [other.at for other in ordered[place + 1:] if other.tab == point.tab or other.item_id == item_id]
        spans.append(WorkSpan(point.tab, point.at, min([done_at, *following]), done_at))
    return spans


def is_head_time(tab: str, moment: datetime, spans: Sequence[WorkSpan]) -> bool:
    """Whether `tab` works the row of `spans` as its head at `moment`: a child tab that takes the row over uses that time as
    the head, so it is not counted as a child's as well."""
    return any(span.tab == tab and span.start <= moment < span.end for span in spans)


def worked_stretches(answer_times: Sequence[datetime], span: WorkSpan) -> list[tuple[int, float]]:
    """The work in `span`, answer by answer: for each answer in it, its place in `answer_times` and the seconds of work that
    end at it, the time between two answers counted at most `ACTIVE_GAP_MAX_MINUTES`."""
    inside = sorted((moment, place) for place, moment in enumerate(answer_times) if span.start <= moment < span.end)
    longest = ACTIVE_GAP_MAX_MINUTES * SECONDS_PER_MINUTE
    befores = [span.start, *(moment for moment, _ in inside)]
    return [(place, min((moment - earlier).total_seconds(), longest)) for earlier, (moment, place) in zip(befores, inside)]


def worked_hours(answer_times: Sequence[datetime], span: WorkSpan) -> float:
    """The hours of work in `span`: the time from its start through each answer in it (`worked_stretches`)."""
    return sum(seconds for _, seconds in worked_stretches(answer_times, span)) / SECONDS_PER_HOUR
