"""When a stored login ends, read from the line Claude Code prints about it, and whether to warn now. Pure: the printed
text is given; nothing is run or read here.

The line (Claude Code's documentation, "Check when a stored login ends") is one of
`Sign-in ends: between <day> and <day> (<time>)`, `Sign-in ends: any day now, ...`, `Sign-in may have ended: ...`, and it
is absent for other credentials or when no day is known.

Used by `expiry_alert.py`.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

BETWEEN = "between"
ANY_DAY = "any_day"
MAY_HAVE_ENDED = "may_have_ended"

# How long before the earlier day the operator is warned. Claude Code's own screen warns from that day on; three days
# ahead leaves a weekend in which to sign in again.
LEAD_DAYS = 3

_LINE_RE = re.compile(r"^\s*Sign-in (?P<verb>ends|may have ended):(?P<rest>.*)$", re.MULTILINE)
_DAY_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
# The mark of a warning about a login whose line names no day.
_UNDATED = "undated"


@dataclass(frozen=True)
class SignInEnd:
    """What the line says: its state, and the first and last day it names (None when it names none)."""
    state: str
    earliest: date | None = None
    latest: date | None = None


def sign_in_end(output: str) -> SignInEnd | None:
    """What the status text `output` says about the end of the login; None when it has no line about it, or a line in a
    form not known here."""
    line = _LINE_RE.search(output)
    if line is None:
        return None
    rest = line.group("rest").strip()
    days = sorted(date.fromisoformat(day) for day in _DAY_RE.findall(rest))
    first, last = (days[0], days[-1]) if days else (None, None)
    if line.group("verb") == "may have ended":
        return SignInEnd(MAY_HAVE_ENDED, first, last)
    if rest.startswith("any day now"):
        return SignInEnd(ANY_DAY, None, last)
    if rest.startswith("between") and days:
        return SignInEnd(BETWEEN, first, last)
    return None


def is_due(end: SignInEnd, today: date) -> bool:
    """Whether the operator is to be warned about this end on `today`."""
    return end.state != BETWEEN or (end.earliest - today).days <= LEAD_DAYS


def judge_expiry(ends: Mapping[str, SignInEnd | None], logins: Mapping[str, str], told: Mapping[str, str],
                 today: date) -> tuple[dict[str, SignInEnd], dict[str, str]]:
    """The accounts to warn about now, and the warnings that hold from now (account → the mark of the end warned
    about). `ends` is each asked account's end, in the order of the settings, and `logins` the login of each account.

    Each account keeps its own stored sign-in, so of one login the account that ends first is warned about, once for
    each end of the login. A warning is forgotten when its account is signed in again (its end is no longer near), so
    that the next account of the login to end is warned about then. An account whose line is absent keeps its warning."""
    held = {account: mark for account, mark in told.items()
            if ends.get(account) is None or is_due(ends[account], today)}
    near: dict[str, list[str]] = {}
    for account, end in ends.items():
        if end is not None and is_due(end, today):
            near.setdefault(logins.get(account, account), []).append(account)
    due: dict[str, SignInEnd] = {}
    for login, accounts in near.items():
        account = min(accounts, key=lambda name: _order_of(ends[name]))
        end = ends[account]
        mark = end.latest.isoformat() if end.latest is not None else _UNDATED
        told_of_login = {mark_held for name, mark_held in held.items() if logins.get(name, name) == login}
        if mark in told_of_login and mark != _UNDATED or mark == _UNDATED and account in held:
            continue
        held[account] = mark
        due[account] = end
    return due, held


def _order_of(end: SignInEnd) -> tuple[int, date]:
    """What sorts the ends that are due, the first to end first: a login that may be over, then one that ends any day,
    then the earliest day."""
    rank = (MAY_HAVE_ENDED, ANY_DAY, BETWEEN).index(end.state)
    return rank, end.earliest or end.latest or date.max
