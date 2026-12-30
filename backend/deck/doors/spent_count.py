"""The parts a count of the records is made of: each answer put to the account whose window paid it and the day it was
given (`usage/answer_accounts.py` says which record it is counted in), the children's and the head's apart, and the head's
hours the same way. An answer in a folder no account of the configuration writes into goes to the account of the table,
marked assumed. Reads the configuration and the records. Used by `doors/actual_fill.py`.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable, NamedTuple, Sequence

from backend.deck.rules.actual_span import SECONDS_PER_HOUR
from backend.deck.rules.spent_part import CHILDREN, HEAD, SpentPart, grouped, japan_day, japan_hour
from backend.deck.rules.totals import DIGITS
from backend.deck.store.scale import RowScales
from backend.usage import answer_accounts


class Use(NamedTuple):
    """An answer and what it used: its cost in USD for a %, or the seconds of work that end at it."""

    record: Path
    message_id: str
    at: datetime
    producer: str
    amount: float


def pct_parts(side: str, uses: Sequence[Use], scales: RowScales, weight_of: Callable[[str], "float | None"],
              day: str) -> list[SpentPart] | None:
    """The % parts of one side, by account and day. None when the window of one of the accounts cannot be weighed. A side
    that used nothing is one part of 0 for the account of the table, on `day`."""
    table = scales.head if side == HEAD else scales.children
    used = [use for use in uses if use.amount]
    parts = []
    for use, (account, assumed) in zip(used, _accounts(used, table.account)):
        weight = table.cost_per_pct if account == table.account else weight_of(account)
        if weight is None:
            return None
        parts.append(SpentPart(side, account, scales.machine, japan_day(use.at), pct=use.amount / weight, cost_per_pct=weight,
                               assumed=assumed, hour=japan_hour(use.at)))
    if not parts:
        return [SpentPart(side, table.account, scales.machine, day, pct=0.0, cost_per_pct=table.cost_per_pct)]
    return [_rounded(part) for part in grouped(parts)]


def hour_parts(uses: Sequence[Use], scales: RowScales, day: str) -> list[SpentPart]:
    """The head's hours by account and day."""
    table = scales.head
    used = [use for use in uses if use.amount]
    parts = [SpentPart(HEAD, account, scales.machine, japan_day(use.at), hours=use.amount / SECONDS_PER_HOUR, assumed=assumed,
                       hour=japan_hour(use.at))
             for use, (account, assumed) in zip(used, _accounts(used, table.account))]
    if not parts:
        return [SpentPart(HEAD, table.account, scales.machine, day, hours=0.0)]
    return [_rounded(part) for part in grouped(parts)]


def stand_in_parts(values: dict[str, float | None], scales: RowScales, machine: str, day: str) -> list[SpentPart]:
    """The parts of what a machine counted without telling them: one assumed part for each side, for the accounts of
    `scales`."""
    head_pct, children_pct, hours = (values[name] for name in ("actual_head_pct", "actual_children_pct", "actual_hours"))
    given = ((HEAD, scales.head, {"pct": head_pct, "cost_per_pct": scales.head.cost_per_pct}, head_pct),
             (CHILDREN, scales.children, {"pct": children_pct, "cost_per_pct": scales.children.cost_per_pct}, children_pct),
             (HEAD, scales.head, {"hours": hours}, hours))
    return [SpentPart(side, scale.account, machine, day, assumed=True, provisional=scales.provisional, **amounts)
            for side, scale, amounts, value in given if value is not None]


def _accounts(uses: Sequence[Use], table_account: str | None) -> list[tuple[str | None, bool]]:
    """(account, assumed) for each of `uses`. Where accounts share a folder, the table's is taken when it is one of them."""
    held = [answer_accounts.Held(use.record, use.message_id, use.at.timestamp(), use.producer) for use in uses]
    found = []
    for accounts in answer_accounts.accounts_of(held) if held else []:
        if not accounts:
            found.append((table_account, True))
        else:
            found.append((table_account if table_account in accounts else accounts[0], False))
    return found


def _rounded(part: SpentPart) -> SpentPart:
    return SpentPart(part.side, part.account, part.machine, part.day,
                     None if part.pct is None else round(part.pct, DIGITS), part.cost_per_pct,
                     None if part.hours is None else round(part.hours, DIGITS), part.assumed, hour=part.hour)
