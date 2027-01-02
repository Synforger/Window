"""The warnings on a row: started late, a deadline past, a due past with no deadline past, a deadline within 3 days, a due within
3 days, a due that falls after the nearest deadline above it or after the due of its parent, a due day pushed later again and again (3 times, or 7 days all together), a goal among more than 7 open
goals, a task open more than 3 days, a size outside the guide, a waiting row that names its condition, a waiting row whose next-check day has passed, a waiting row not touched
for 5 days, a `someday` row not touched for 14, a task that has not said what it needs first,
a due day later than the work reaches (`rules/due_reach.py`). Pure. A mark is only returned: no write is refused for it. The days are counted
from the last line of the row's record. Used by `service/read_service.py`.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Mapping, Sequence

from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.rules.dates import parse_date, parse_time
from backend.deck.rules.due_reach import day_beyond_reach, followed_of, rows_needed
from backend.deck.rules.due_slips import DueSlip
from backend.deck.rules.hand_position import ancestors
from backend.deck.rules.operator_waits import operator_waits
from backend.deck.rules.prerequisites import depends_unwritten, rows_with_lines
from backend.deck.rules.required_fields import is_blank
from backend.deck.rules.wait_rules import next_check_has_passed
from backend.deck.rules.thresholds import (
    DATE_SOON_DAYS, GOAL_DAYS_MAX, GOAL_DAYS_MIN, OPEN_DAYS_MAX, OPEN_GOALS_MAX, PROJECT_DAYS_MAX, PROJECT_DAYS_MIN,
    SOMEDAY_STALE_DAYS, TASK_HOURS_MAX, TASK_HOURS_MIN, WAIT_STALE_DAYS,
)
from backend.deck.vocabulary import CLOSED_STATES, Level, Mark, State

# The marks the review shows (the rest are warnings on a row, shown beside it). `DUE_PASSED` is the weaker form of
# `OVERDUE`: a due is a target day the team set (often copied from the rough date of an outside list), a deadline is a promise.
REVIEW_MARKS = frozenset({Mark.OVERDUE, Mark.DUE_PASSED, Mark.DEADLINE_SOON, Mark.DATE_SOON, Mark.WAIT_HAS_CONDITION, Mark.WAIT_STALE, Mark.SOMEDAY_STALE, Mark.NEXT_CHECK_PASSED})


def marks_of(item: Item, items_by_id: Mapping[int, Item], today: date, now: datetime, last_changed: datetime | None = None,
             slip: DueSlip | None = None, behind_operator: bool = False, has_line: bool = False, too_many_goals: bool | None = None, needed: Sequence[Item | None] = ()) -> list[Mark]:
    """The marks on `item`. A done or cancelled row has none. `last_changed` is the time of the last line of its record
    (the time it was last written when that is not given); `slip` is how its due day was pushed (`rules/due_slips.py`); `behind_operator` says that
    it waits behind a row that waits for the operator (`rules/operator_waits.py`); `has_line` that it has a `depends` line;
    `too_many_goals` that the book holds too many open goals (counted here when that is not given);
    `needed` are the rows of its `depends` lines."""
    if item.state in CLOSED_STATES:
        return []
    marks: list[Mark] = []
    start, due, deadline = parse_date(item.start_planned), parse_date(item.due), parse_date(item.deadline)
    soon_limit = today + timedelta(days=DATE_SOON_DAYS)
    if start is not None and start < today and item.state is State.TODO:
        marks.append(Mark.LATE_START)
    if deadline is not None and deadline < today:
        marks.append(Mark.OVERDUE)
    elif due is not None and due < today:
        marks.append(Mark.DUE_PASSED)
    if deadline is not None and today <= deadline <= soon_limit:
        marks.append(Mark.DEADLINE_SOON)
    if due is not None and today <= due <= soon_limit:
        marks.append(Mark.DATE_SOON)
    if due is not None and (limit := _nearest_deadline_above(item, items_by_id)) is not None and due > limit:
        marks.append(Mark.DUE_AFTER_DEADLINE)
    if due is not None and (parent_due := _parent_due(item, items_by_id)) is not None and due > parent_due:
        marks.append(Mark.DUE_AFTER_PARENT_DUE)
    if slip is not None and slip.is_slipping:
        marks.append(Mark.DUE_SLIPPING)
    if _is_open_goal(item) and (_has_too_many_goals(items_by_id) if too_many_goals is None else too_many_goals):
        marks.append(Mark.TOO_MANY_GOALS)
    if _is_open_too_long(item, now):
        marks.append(Mark.OPEN_TOO_LONG)
    if _is_off_guide(item, start, due, deadline):
        marks.append(Mark.SIZE_OFF_GUIDE)
    if item.state is State.WAITING and not is_blank(item.wait_condition):
        marks.append(Mark.WAIT_HAS_CONDITION)
    if next_check_has_passed(item, today):
        marks.append(Mark.NEXT_CHECK_PASSED)
    quiet_days = _days_quiet(item, now, last_changed)
    # a row with a time starts by itself then: nobody has to come back to it
    if item.state is State.WAITING and item.wait_until is None and quiet_days >= WAIT_STALE_DAYS:
        marks.append(Mark.WAIT_STALE)
    if item.state is State.SOMEDAY and quiet_days >= SOMEDAY_STALE_DAYS:
        marks.append(Mark.SOMEDAY_STALE)
    if behind_operator:
        marks.append(Mark.WAITS_ON_OPERATOR)
    if depends_unwritten(item, has_line):
        marks.append(Mark.DEPENDS_UNWRITTEN)
    if day_beyond_reach(item, needed, now, followed=followed_of(item, items_by_id)):
        marks.append(Mark.DUE_BEYOND_WORK)
    return marks


def all_marks(items: Sequence[Item], today: date, now: datetime, last_changed: Mapping[int, datetime] | None = None,
              slips: Mapping[int, DueSlip] | None = None, links: Sequence[Link] = ()) -> dict[int, list[Mark]]:
    """The marks of every row of `items` that has any, by id. `last_changed` gives the time of the last line of each row's
    record, `slips` the pushes of each row's due day, `links` the lines of the book."""
    by_id = {item.id: item for item in items if item.id is not None}
    behind = operator_waits(by_id, links)
    with_lines = rows_with_lines(links)
    too_many_goals = _has_too_many_goals(by_id)
    needed = rows_needed(links, by_id)
    found = {item.id: marks_of(item, by_id, today, now, (last_changed or {}).get(item.id), (slips or {}).get(item.id), item.id in behind,
                               item.id in with_lines, too_many_goals, needed.get(item.id, ()))
             for item in items if item.id is not None}
    return {item_id: marks for item_id, marks in found.items() if marks}


def _nearest_deadline_above(item: Item, items_by_id: Mapping[int, Item]) -> date | None:
    for parent in ancestors(item, items_by_id):
        if (deadline := parse_date(parent.deadline)) is not None:
            return deadline
    return None


def _parent_due(item: Item, items_by_id: Mapping[int, Item]) -> date | None:
    parent = items_by_id.get(item.parent_id) if item.parent_id is not None else None
    return parse_date(parent.due) if parent is not None else None


def _is_open_goal(item: Item) -> bool:
    return item.level is Level.GOAL and item.state not in CLOSED_STATES and item.permanent_key is None


def _has_too_many_goals(items_by_id: Mapping[int, Item]) -> bool:
    """Whether the book holds more open goals than `OPEN_GOALS_MAX` (a standing goal is not counted)."""
    return sum(1 for row in items_by_id.values() if _is_open_goal(row)) > OPEN_GOALS_MAX


def _is_open_too_long(item: Item, now: datetime) -> bool:
    if item.level is not Level.TASK or item.state in (State.PROVISIONAL, State.SOMEDAY):
        return False
    opened = parse_time(item.created_at)
    return opened is not None and now - opened > timedelta(days=OPEN_DAYS_MAX)


def _days_quiet(item: Item, now: datetime, last_changed: datetime | None) -> float:
    moment = last_changed or parse_time(item.updated_at) or now
    return (now - moment) / timedelta(days=1)


def _is_off_guide(item: Item, start: date | None, due: date | None, deadline: date | None) -> bool:
    """Whether the size of `item` is outside the guide of its level: a task by its estimate of hours, a project and a goal by
    the days from their planned start to their end date. A row without those numbers is not off."""
    if item.level is Level.TASK:
        # the size of a task is what its tab read it at, where that is kept: a corrected value is an average of others
        hours = item.estimate_hours if item.estimate_read is None else json.loads(item.estimate_read).get("hours")
        return hours is not None and not TASK_HOURS_MIN <= hours <= TASK_HOURS_MAX
    if item.level not in (Level.PROJECT, Level.GOAL):
        return False
    end = (due or deadline) if item.level is Level.PROJECT else (deadline or due)
    if start is None or end is None:
        return False
    low, high = (PROJECT_DAYS_MIN, PROJECT_DAYS_MAX) if item.level is Level.PROJECT else (GOAL_DAYS_MIN, GOAL_DAYS_MAX)
    return not low <= (end - start).days <= high
