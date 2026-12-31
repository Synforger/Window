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


def judge_expiry(ends: Mapping[str, SignInEnd | None], told: Mapping[str, str],
                 today: date) -> tuple[dict[str, SignInEnd], dict[str, str]]:
    """The logins to warn about now, and the warnings that hold from now (login → the mark of the end warned about).
    One warning for one end of one login: a login signed in again names another last day. A login whose line is absent
    keeps what was told."""
    due: dict[str, SignInEnd] = {}
    held = dict(told)
    for login, end in ends.items():
        if end is None:
            continue
        if not is_due(end, today):
            held.pop(login, None)
            continue
        mark = end.latest.isoformat() if end.latest is not None else _UNDATED
        if held.get(login) == mark or mark == _UNDATED and login in held:
            continue
        held[login] = mark
        due[login] = end
    return due, held
