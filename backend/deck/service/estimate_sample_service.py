"""The done tasks an estimate is corrected by, as `rules/estimate_hours.py` and `rules/estimate_pct.py` take them: what each was read
at and what it took. A row from before the read was kept is read at its own estimate, unless that was copied from its actual (the head's
two the same); an estimate the operator wrote is not a read. Runs inside the transaction or the read of the caller. Used by
`service/estimate_read_service.py`.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Callable

from backend.deck.rules.dates import parse_time
from backend.deck.rules.estimate_hours import SOURCE_OPERATOR, DoneHours
from backend.deck.rules.estimate_pct import DoneAmounts
from backend.deck.rules.spent_part import CHILDREN, HEAD
from backend.deck.store import item_rows
from backend.deck.vocabulary import WriterKind

# What 1% of an account's window costs now; None where that cannot be said.
WeightOf = Callable[[str], "float | None"]


def done_hours(connection: sqlite3.Connection) -> list[DoneHours]:
    """The done tasks the factor of the hours is taken from, oldest first."""
    found = []
    for row in item_rows.done_tasks(connection):
        if row.actual_hours is None:
            continue
        read = json.loads(row.read_json or "{}").get("hours")
        # with no read kept the row's own estimate stands in, unless the operator wrote it or it was copied from the actual
        theirs = row.source == SOURCE_OPERATOR or (row.source is None and row.wrote == WriterKind.HUMAN.value)
        if row.read_json is None and not theirs and not _copied(row):
            read = row.estimate_hours
        if read is None or read <= 0:
            continue
        found.append(DoneHours((row.children_estimate or 0) > 0, read, row.actual_hours, seconds(row.created_at, row.done_at), row.done_at))
    return sorted(found, key=lambda task: task.done_at)


def done_amounts(connection: sqlite3.Connection, weight_of: WeightOf) -> list[DoneAmounts]:
    """The done tasks the factors of the shares are taken from, oldest first, as weights. One with a share that cannot be weighed, with
    nothing read or with no actual of the head is left out; a child side that used nothing counts as 0."""
    found = []
    for row in item_rows.done_tasks(connection):
        parts = json.loads(row.parts_json)
        if row.shares_wrote == WriterKind.HUMAN.value or row.head_actual is None or not any(part[0] == HEAD for part in parts):
            continue
        kept = json.loads(row.read_json or "{}")
        reads = []
        for side, estimate, cost, account in ((HEAD, row.head_estimate, row.head_cost, row.head_account),
                                              (CHILDREN, row.children_estimate, row.children_cost, row.children_account)):
            if side in kept:
                estimate, cost = kept[side]["pct"], kept[side]["cost"] or cost
            elif _copied(row):
                estimate = None
            reads.append(_weight(estimate, cost, account, weight_of))
        used = {HEAD: 0.0, CHILDREN: 0.0}
        for side, account, pct, cost in parts:
            weight = _weight(pct, cost, account, weight_of)
            used[side] = None if weight is None or used[side] is None else used[side] + weight
        if None in reads or None in used.values() or sum(reads) <= 0:
            continue
        found.append(DoneAmounts(reads[0], reads[1], used[HEAD], used[CHILDREN], seconds(row.created_at, row.done_at), row.done_at))
    return sorted(found, key=lambda task: task.done_at)


def seconds(start: str, end: str) -> float:
    begun, ended = parse_time(start), parse_time(end)
    return max(0.0, (ended - begun).total_seconds()) if begun and ended else 0.0


def _copied(row: item_rows.DoneTaskRow) -> bool:
    return row.head_estimate is not None and row.head_estimate == row.head_actual


def _weight(pct: float | None, cost: float | None, account: str | None, weight_of: WeightOf) -> float | None:
    if pct is None:
        return None
    if pct == 0:
        return 0.0
    cost = cost or (weight_of(account) if account else None)
    return None if cost is None else pct * cost
