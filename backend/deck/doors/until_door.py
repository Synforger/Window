"""What `wait --until` names on this machine, and whether a usage window a row waits for moved on: the account that holds the row and the rows of the
rate-limit log and the hold lines are read here (`rules/wait_until.py` judges them). Used by `routes/deck.py` (the write) and `doors/run_door.py` (the look
of the patrol).
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Mapping

from backend.account_hold import hold_judgement, hold_settings
from backend.deck.doors.holder_accounts import HolderAccounts
from backend.deck.refused import Refused
from backend.deck.rules.dates import parse_time
from backend.deck.rules.wait_until import WINDOW_WORD, Until, moved_on, nearer_window, time_of
from backend.deck.service import read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.usage.limit_state import UNNAMED_ROW_ACCOUNT
from backend.usage.usage import read_all_rate_limits_tail


def until_of(database: DeckDatabase, item_id: int, words: str) -> Until:
    """What `words` name for the row: a time with its offset, or the reset of the window of the holder's account that is nearer its limit."""
    if words.strip() != WINDOW_WORD:
        if (named := time_of(words)) is None:
            raise Refused(["invalid_value:until"])
        return Until(named)
    item = read_service.get_item(database, item_id)
    account = HolderAccounts.read().of(item.assignee)[0] or UNNAMED_ROW_ACCOUNT
    moment = parse_time(database.now())
    window = nearer_window(read_all_rate_limits_tail(), account, moment) if moment is not None else None
    if window is None:
        raise Refused(["until_window_unread"])
    return Until(window.resets_at, {"account": account, "window": window.name})


def _lines(account: str) -> dict[str, int]:
    """The line of each window of the account that its hold rule gives one."""
    rule = hold_settings.read_rules().get(account)
    if rule is None:
        return {}
    found = {"five_hour_pct": rule.five_hour_at_pct, "seven_day_pct": hold_judgement.hold_line_pct(rule, time.time())}
    return {name: line for name, line in found.items() if line is not None}


def window_moved_on(database: DeckDatabase, window: Mapping[str, str], wait_until: str) -> str | None:
    """The later time the window a row waits for comes back at, when it is still at its line."""
    moment: datetime | None = parse_time(database.now())
    if moment is None:
        return None
    account = window["account"]
    return moved_on(read_all_rate_limits_tail(), account, window["window"], _lines(account), wait_until, moment)
