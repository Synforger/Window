"""Which stretches of which conversations a row's actuals are counted from, how much of each is the row's, and how many hours
of work a conversation shows. A tab has a row in hand from taking it up (`rules/tab_hands.py`), and its work at a moment is
shared equally among the rows it has in hand then, so a stretch carries the row's share (`WorkSpan.share`) and a row is cut
into stretches where that share changes. A child tab that keeps no rows is work of the rows the tab that opened it had in hand
at that moment: what it uses is counted on to the done (`WorkSpan.children_end`), shared equally among those of the rows that
are not done yet at the moment it is used (`child_share`).
The unit is the tab, not one conversation: a tab changes its conversation at a rollover, so a row may be taken up in one
conversation and done in the next. The hours are the time between the answers of the tab, a long gap counting for no more than
`ACTIVE_GAP_MAX_MINUTES`.
Pure. Used by `doors/actual_fill.py` and `doors/actual_peer.py`.
"""
from __future__ import annotations

from bisect import bisect_left
from datetime import datetime
from typing import Mapping, NamedTuple, Sequence

from backend.deck.rules.tab_hands import InHand
from backend.deck.rules.thresholds import ACTIVE_GAP_MAX_MINUTES

SECONDS_PER_HOUR = 3600.0
SECONDS_PER_MINUTE = 60.0


class WorkSpan(NamedTuple):
    """The stretch `start` to `end` of the work of `tab`, of which `share` is the row's. The child tabs opened in it are counted
    up to `children_end`. `since` is when the tab took the row up (the time before its first answer in the stretch is counted
    from there on), `start` when None. `row` is how the row is written, `<book>#<number>`, empty when the caller does not say:
    then a child tab is counted by when it was opened, whatever rows it keeps. `hands` is the number of rows the tab has in hand
    in the stretch, the row among them, and `others_done` when those of the others that were done before the row were."""

    tab: str
    start: datetime
    end: datetime
    children_end: datetime
    share: float = 1.0
    since: datetime | None = None
    row: str = ""
    hands: int = 1
    others_done: tuple[datetime, ...] = ()


def work_spans(held: Sequence[InHand], item_id: int, done_at: datetime, row: str = "",
               done: Mapping[int, Sequence[datetime]] | None = None) -> list[WorkSpan]:
    """The stretches counted for the row `item_id` done at `done_at`: the times a tab has it in hand up to the done, cut where
    the rows that tab has in hand change. `done` says when the other rows were done (`tab_hands.done_moments`)."""
    spans: list[WorkSpan] = []
    for mine in held:
        if mine.item_id != item_id or mine.start >= done_at:
            continue
        end = done_at if mine.end is None else min(mine.end, done_at)
        others = [other for other in held if other.tab == mine.tab and other.item_id != item_id]
        cuts = sorted({mine.start, end, *(moment for other in others for moment in (other.start, other.end)
                                          if moment is not None and mine.start < moment < end)})
        for start, stop in zip(cuts, cuts[1:]):
            beside = [other for other in others if other.start <= start and (other.end is None or start < other.end)]
            hands = 1 + len(beside)
            others_done = tuple(sorted(moment for other in beside
                                       if (moment := next((at for at in (done or {}).get(other.item_id, ()) if start <= at < done_at), None))))
            last = next((place for place in reversed(range(len(spans))) if spans[place].tab == mine.tab), None)
            if last is not None and (spans[last].end, spans[last].hands, spans[last].others_done) == (start, hands, others_done):
                spans[last] = spans[last]._replace(end=stop)
            else:
                spans.append(WorkSpan(mine.tab, start, stop, done_at, 1 / hands, mine.start, row, hands, others_done))
    return spans


def child_share(span: WorkSpan, moment: datetime) -> float:
    """The row's share of what a child tab that keeps no rows, opened in `span`, used at `moment`: the share of a row that was
    done by then goes in equal parts to the ones that are left."""
    left = span.hands - sum(1 for done in span.others_done if done <= moment)
    return span.share * span.hands / left


def is_head_time(tab: str, moment: datetime, spans: Sequence[WorkSpan]) -> bool:
    """Whether `tab` works the row of `spans` as its head at `moment`: a child tab that takes the row over uses that time as
    the head, so it is not counted as a child's as well."""
    return any(span.tab == tab and span.start <= moment < span.end for span in spans)


class TimeOrder(NamedTuple):
    """The times of some answers from the earliest (`moments`), and the place each had where they were given (`places`)."""

    moments: tuple[datetime, ...]
    places: tuple[int, ...]


def in_time_order(answer_times: Sequence[datetime]) -> TimeOrder:
    """`answer_times` ready to be looked up by time, so that one sort serves every stretch asked about."""
    places = tuple(sorted(range(len(answer_times)), key=answer_times.__getitem__))
    return TimeOrder(tuple(answer_times[place] for place in places), places)


def worked_stretches(answer_times: TimeOrder, span: WorkSpan) -> list[tuple[int, float]]:
    """The work in `span`, answer by answer: for each answer in it, its place in `answer_times` and the seconds of work that
    end at it, the time between two answers counted at most `ACTIVE_GAP_MAX_MINUTES`. The first is counted from the answer
    before it since the row was taken up, or from then."""
    moments, places = answer_times
    begin, stop = bisect_left(moments, span.start), bisect_left(moments, span.end)
    longest = ACTIVE_GAP_MAX_MINUTES * SECONDS_PER_MINUTE
    since = span.since or span.start
    first = moments[begin - 1] if begin and since <= moments[begin - 1] else since
    befores = [first, *moments[begin:stop]]
    return [(place, min((moment - earlier).total_seconds(), longest))
            for earlier, moment, place in zip(befores, moments[begin:stop], places[begin:stop])]


def worked_hours(answer_times: TimeOrder, span: WorkSpan) -> float:
    """The hours of work in `span` (`worked_stretches`), the whole of them whatever share of the span is the row's."""
    return sum(seconds for _, seconds in worked_stretches(answer_times, span)) / SECONDS_PER_HOUR
