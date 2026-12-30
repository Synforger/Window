"""The outlook for each account: its 7-day window now (when it resets and what is left of it, from the usage the statusline
records), what the rows due in that window were estimated at and have left, and what was used in it (`rules/outlook_window.py`), in %
of the window. A window is the seven days that end at the account's `seven_day_resets_at` (for an account only the other machine runs
on, the one that machine last gave). The accounts are those the table of accounts by tier names, and any other that holds
something in its window. `unknown` says that the planned amounts of an account leave out what could not be turned into its %.
Reads only. Used by
`routes/deck.py` and `routes/deck_operator.py`.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Sequence

from backend.deck.doors.account_tables import read_reckoning
from backend.deck.doors.yardstick import Yardstick
from backend.deck.rules.outlook_window import AccountFigures, Window, figures_by_account, over_of
from backend.deck.rules.totals import Amounts
from backend.deck.service import read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.usage.usage import latest_from_tail, read_all_rate_limits_tail

WINDOW_DAYS = 7


def read_outlook(books: Sequence[tuple[str, DeckDatabase]], today: date) -> dict[str, Any]:
    """The outlook over the rows of `books`: one entry for each account."""
    yardstick = Yardstick.read()
    named = yardstick.accounts.names()
    reckonings = [(database, read_reckoning(database, yardstick)) for _name, database in books]
    used = {part.account for _database, reckoning in reckonings for parts in reckoning.parts.values() for part in parts}
    theirs = {account for machine in yardstick.others for account in yardstick.of_machine(machine).accounts.names()}
    accounts = [*named, *sorted((used | theirs) - set(named) - {None})]
    tail = read_all_rate_limits_tail()
    usage = {account: latest_from_tail(tail, account_id=account) for account in accounts}
    # an account this machine's usage records say nothing of resets when the machine that runs on it last said
    resets = {account: at for table in yardstick.others.values() for account, at in table.resets.items()}
    ends = {account: _end_of(row.get("seven_day_resets_at") or resets.get(account)) for account, row in usage.items()}
    windows = {account: Window((end - timedelta(days=WINDOW_DAYS)).astimezone().date(), end.astimezone().date(),
                               end - timedelta(days=WINDOW_DAYS), end)
               for account, end in ends.items() if end is not None}
    figures = {account: AccountFigures() for account in windows}
    for database, reckoning in reckonings:
        for account, part in figures_by_account(read_service.list_items(database), windows, reckoning, today=today).items():
            figures[account] = figures[account].plus(part)
    return {"ok": True, "today": today.isoformat(),
            "accounts": [_entry(account, ends.get(account), usage[account], figures.get(account, AccountFigures()))
                         for account in usage if account in named or figures.get(account, AccountFigures()).rows]}


def _end_of(seconds: object) -> datetime | None:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds <= 0:
        return None
    return datetime.fromtimestamp(seconds, tz=timezone.utc)


def _entry(account: str, end: datetime | None, usage: dict[str, Any], figures: AccountFigures) -> dict[str, Any]:
    used = usage.get("seven_day_pct")
    used_pct = float(used) if isinstance(used, (int, float)) and not isinstance(used, bool) else None
    remaining = None if used_pct is None else max(0.0, 100.0 - used_pct)
    open_pct = _pct(figures.planned_open)
    return {"account": account,
            "window_start": (end - timedelta(days=WINDOW_DAYS)).isoformat() if end is not None else None,
            "window_end": end.isoformat() if end is not None else None,
            "used_pct": used_pct, "remaining_pct": remaining,
            "planned": _amounts(figures.planned), "planned_open": _amounts(figures.planned_open),
            "actual": _amounts(figures.actual), "rows": figures.rows,
            "over": over_of(open_pct, remaining, figures.unknown), "unknown": figures.unknown}


def _pct(amounts: Amounts) -> float:
    return amounts.head_pct + amounts.children_pct


def _amounts(amounts: Amounts) -> dict[str, float]:
    return {"head_pct": amounts.head_pct, "children_pct": amounts.children_pct, "hours": amounts.hours, "pct": _pct(amounts)}
