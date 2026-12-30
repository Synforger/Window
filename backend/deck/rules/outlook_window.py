"""What is planned and what has been used in the 7-day window of each account. What was used is counted in the window of
the day it was used, on the account that paid it. What was planned, and what of it is left, is counted for the leaves of the
rows (the lowest rows that hold a value) in the window their due day falls in (the leaf's own due, else that of the nearest
row above it that has one), and in the window that holds today for an open leaf whose due day is past: the head's side and
the hours on the `head` account of the holder's tier, the children's side on its `child` account. A window is a half-open
run of days `[start, end)`. A cancelled row, and what lies under it, is left out. Pure. Used by `doors/outlook.py`.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time
from typing import Mapping, Sequence

from backend.deck.item import Item
from backend.deck.rules.account_use import Reckoning, holds_a_value, use_of_row
from backend.deck.rules.dates import parse_date
from backend.deck.rules.spent_part import CHILDREN, HEAD, JAPAN, SIDES, SpentPart
from backend.deck.rules.totals import Amounts
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, State


@dataclass(frozen=True, slots=True)
class Window:
    """The days of an account's 7-day window: `start` is the first day, `end` the day it resets (not in the window).
    `resets_from` and `resets_at` are the moments it started and resets, where they are known: what was used on one of those
    two days is in the window or not by its hour."""

    start: date
    end: date
    resets_from: datetime | None = None
    resets_at: datetime | None = None

    def holds(self, day: date) -> bool:
        return self.start <= day < self.end

    def holds_use(self, day: date, hour: int | None) -> bool:
        """Whether what was used on `day` in Japan, in its hour `hour`, came out of this window; by the day alone where the
        hour or the moments are not known."""
        if hour is None or self.resets_from is None or self.resets_at is None:
            return self.holds(day)
        return self.resets_from <= datetime.combine(day, time(hour), JAPAN) < self.resets_at


@dataclass(frozen=True, slots=True)
class AccountFigures:
    """What an account's window holds: all that was planned of the leaves due in it, what of that is left, what has been
    used in it, and how many leaves count. `unknown` says that some amount could not be turned into the account's %, so the
    planned sums leave it out."""

    planned: Amounts = Amounts()
    planned_open: Amounts = Amounts()
    actual: Amounts = Amounts()
    rows: int = 0
    unknown: bool = False

    def plus(self, other: AccountFigures) -> AccountFigures:
        return AccountFigures(self.planned.plus(other.planned), self.planned_open.plus(other.planned_open),
                              self.actual.plus(other.actual), self.rows + other.rows, self.unknown or other.unknown)


def over_of(open_pct: float, remaining: float | None, unknown: bool) -> bool | None:
    """Whether what is left to use is more than what is left of the window; None when that cannot be said (`unknown`: some
    amount is left out of `open_pct` because it could not be turned into the account's %)."""
    if remaining is None:
        return None
    if open_pct > remaining:
        return True
    return None if unknown else False


def figures_by_account(items: Sequence[Item], windows: Mapping[str, Window], reckoning: Reckoning, *,
                       today: date | None = None) -> dict[str, AccountFigures]:
    """The figures of each account that has a window, over the rows of one book."""
    by_id = {item.id: item for item in items}
    children: dict[int | None, list[Item]] = {}
    for item in items:
        children.setdefault(item.parent_id, []).append(item)
    found: dict[str, AccountFigures] = {account: AccountFigures() for account in windows}
    for leaf in _leaves(None, children, reckoning):
        counted: dict[str, AccountFigures] = {}
        _plan(counted, leaf, by_id, windows, reckoning, today)
        _use(counted, reckoning.parts.get(leaf.id or 0, ()), windows)
        for account, figures in counted.items():
            found[account] = found[account].plus(replace(figures, rows=1))
    return found


def _plan(counted: dict[str, AccountFigures], leaf: Item, by_id: Mapping[int | None, Item], windows: Mapping[str, Window],
          reckoning: Reckoning, today: date | None) -> None:
    """What the leaf was estimated at and has left, on the accounts its tier's tabs run on now."""
    day = parse_date(_inherited(leaf, by_id, "due"))
    tier = holder_of(leaf, by_id)
    if day is None or tier is None:
        return
    open_row = leaf.state not in CLOSED_STATES
    if open_row and today is not None and day < today:
        day = today
    use = use_of_row(leaf, tier, reckoning)
    hours = leaf.estimate_hours or 0.0
    used_hours = sum(part.hours or 0.0 for part in reckoning.parts.get(leaf.id or 0, ()))
    hours_of = {HEAD: (hours, max(0.0, hours - used_hours) if open_row else 0.0), CHILDREN: (0.0, 0.0)}
    for side, account in zip(SIDES, reckoning.table_of(leaf.id).accounts_of(tier)):
        if account not in windows or not windows[account].holds(day):
            continue
        estimate, left = use.estimate.get((side, account), 0.0), use.left.get((side, account), 0.0)
        planned_hours, open_hours = hours_of[side]
        _add(counted, account, AccountFigures(_amounts(side, estimate, planned_hours), _amounts(side, left, open_hours),
                                              unknown=estimate is None or left is None))


def _use(counted: dict[str, AccountFigures], parts: Sequence[SpentPart], windows: Mapping[str, Window]) -> None:
    for part in parts:
        day = parse_date(part.day)
        if part.account in windows and day is not None and windows[part.account].holds_use(day, part.hour):
            _add(counted, part.account, AccountFigures(actual=_amounts(part.side, part.pct, part.hours or 0.0)))


def _add(counted: dict[str, AccountFigures], account: str, figures: AccountFigures) -> None:
    counted[account] = counted.get(account, AccountFigures()).plus(figures)


def _amounts(side: str, pct: float | None, hours: float) -> Amounts:
    return Amounts(pct or 0.0, 0.0, hours) if side == HEAD else Amounts(0.0, pct or 0.0, hours)


def _leaves(parent_id: int | None, children: Mapping[int | None, list[Item]], reckoning: Reckoning) -> list[Item]:
    """The leaves under `parent_id`: of each row, the leaves below it, else the row itself when it holds a value."""
    found: list[Item] = []
    for item in children.get(parent_id, []):
        if item.state is State.CANCELLED:
            continue
        below = _leaves(item.id, children, reckoning)
        if below:
            found.extend(below)
        elif holds_a_value(item, reckoning):
            found.append(item)
    return found


def _inherited(item: Item, by_id: Mapping[int | None, Item], name: str) -> str | None:
    """The value of `name` on the row, else on the nearest row above it that has one."""
    current: Item | None = item
    while current is not None:
        value = getattr(current, name)
        if value:
            return value
        current = by_id.get(current.parent_id) if current.parent_id is not None else None
    return None


def holder_of(item: Item, by_id: Mapping[int | None, Item]) -> str | None:
    """The tier that holds the leaf: its assignee, else the assignee, else the owner, of the nearest row above. A leaf the
    operator holds is the operator's time, spent from no account."""
    current: Item | None = item
    while current is not None:
        if current.assignee == OPERATOR:
            return None
        for value in (current.assignee, current.owner):
            if value:
                return value
        current = by_id.get(current.parent_id) if current.parent_id is not None else None
    return None
