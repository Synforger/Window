"""The latest due day a task may be given: the moment its work can begin, plus a day for each working day of its estimate. A day later than that
has to be fitted to something the row says (a row it needs first, an event, a time it waits for), or the row is put away for `someday`. Pure: it
reads the rows and the time it is given. Used by `rules/marks.py`, `service/due_reach_service.py` and `service/follow_service.py`.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from typing import Mapping, Sequence

from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.rules.dates import parse_date, parse_time
from backend.deck.rules.due_follows import AFTER_KIND, DEADLINE_KIND, EVENT_KIND, OPERATOR_FOLLOW, Follow, parse_follow
from backend.deck.rules.thresholds import DUE_REACH_DAYS_MIN, DUE_REACH_HOURS_PER_DAY
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, Level, LinkKind, State

# The code of a due day past the line; what follows the colon is the latest day that may be given.
DUE_BEYOND_CODE = "due_beyond_work"
# The states of a task whose due day is held to the line (a provisional row is not yet anyone's, a someday row holds no date).
REACH_STATES = frozenset({State.TODO, State.DOING, State.WAITING})
# The follows that fit a due day to something outside the work, so no line is drawn.
_UNBOUND_FOLLOWS = frozenset({DEADLINE_KIND, EVENT_KIND, OPERATOR_FOLLOW})


def is_held_to_reach(item: Item) -> bool:
    """Whether the due day of `item` is held to the line: an open task of a tab's that is no standing row and mirrors no outside list."""
    return (item.level is Level.TASK and item.state in REACH_STATES and item.assignee != OPERATOR
            and item.permanent_key is None and item.source_name is None)


def rows_needed(links: Sequence[Link], items_by_id: Mapping[int, Item]) -> dict[int, list[Item | None]]:
    """The rows each row needs first, by its number; `None` for a line to another Deck file, which cannot be looked at."""
    needed: dict[int, list[Item | None]] = {}
    for link in links:
        if link.kind is LinkKind.DEPENDS:
            needed.setdefault(link.item_id, []).append(items_by_id.get(link.other_id) if link.other_id is not None else None)
    return needed


def followed_of(item: Item, items_by_id: Mapping[int, Item]) -> Item | None:
    """The row the due day of `item` comes after (`after:<row>`), None when it follows none or the row is not there."""
    follow = parse_follow(item.due_follows)
    return items_by_id.get(int(follow.target)) if isinstance(follow, Follow) and follow.kind == AFTER_KIND else None


def latest_due(item: Item, needed: Sequence[Item | None], now: datetime, *, followed: Item | None = None,
               count_closed: bool = False) -> date | None:
    """The latest day `item` may be due, on this machine's calendar; None when there is no line: the row waits for the operator, its day is
    fitted to a deadline, an event or the operator's word, or a row it needs first is open with no due day or is in another Deck file.
    `needed` are the rows of its `depends` lines and `followed` the row of `after:<row>`. `count_closed` counts the due days of the rows that
    are closed already too: the line as it stood before they were finished."""
    if not is_held_to_reach(item) or (item.waiting_on or "").strip() == OPERATOR:
        return None
    follow = parse_follow(item.due_follows)
    if isinstance(follow, Follow):
        if follow.kind in _UNBOUND_FOLLOWS:
            return None
        if follow.kind == AFTER_KIND:
            needed = [*needed, followed]
    begins = [now]
    for other in needed:
        if other is None:
            return None
        is_open = other.state not in CLOSED_STATES
        if not is_open and not count_closed:
            continue
        day = parse_date(other.due)
        if day is not None:
            begins.append(datetime.combine(day, time.max).astimezone())
        elif is_open:
            return None
    if until := parse_time(item.wait_until):
        begins.append(until)
    looked_at = parse_date(item.next_check)
    if looked_at is not None and ((item.waiting_on or "").strip() or (item.wait_condition or "").strip()):
        begins.append(datetime.combine(looked_at, time.min).astimezone())
    days = max(DUE_REACH_DAYS_MIN, math.ceil((item.estimate_hours or 0) / DUE_REACH_HOURS_PER_DAY))
    return (max(begins) + timedelta(days=days)).astimezone().date()


def day_beyond_reach(item: Item, needed: Sequence[Item | None], now: datetime, *, followed: Item | None = None,
                     count_closed: bool = False) -> date | None:
    """The latest day `item` may be due when its due day is later than that; None when it is not."""
    due = parse_date(item.due)
    if due is None:
        return None
    latest = latest_due(item, needed, now, followed=followed, count_closed=count_closed)
    return latest if latest is not None and due > latest else None
