"""The two shares a task is likely to use, its tab's and its child tabs', from what the tab reads and how far the readings of done
tasks were off, each side by itself: the read times (10 × read + the actuals) ÷ (10 × read + the reads) of the newest done tasks like it.
Like it: handed to a child tab or not, and a read of both sides together of about the same weight; and, as for the hours, one that
stayed open at least as long. Amounts are weights (the cost the usage records put on them), so that tasks of accounts whose windows
differ are added alike. Pure. Used by `service/estimate_read_service.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from backend.deck.rules.estimate_hours import MINIMUM_COUNT, RECENT_COUNT

# How many reads of the row's own side hold that side's factor near 1.
PRIOR_READS = 10
# The weights of a read of both sides that part a small task from a middle one and a middle one from a large one.
SIZE_EDGES = (6.3, 25.4)


@dataclass(frozen=True, slots=True)
class DoneAmounts:
    """One done task: what it was read at and what it used on each side (weights), and how long it was open (seconds)."""

    head_read: float
    children_read: float
    head_actual: float
    children_actual: float
    open_seconds: float
    done_at: str


@dataclass(frozen=True, slots=True)
class Factors:
    """The factors of the two sides, and which done tasks spoke (`group`, as for the hours)."""

    head: float
    children: float
    count: int
    group: str


def size_of(weight: float) -> int:
    return sum(weight >= edge for edge in SIZE_EDGES)


def factors(tasks: Sequence[DoneAmounts], head_read: float, children_read: float, open_seconds: float) -> Factors:
    """The factors for a row read at these weights. `tasks` are oldest first; `open_seconds` is how long the row has been open."""
    handed, size = children_read > 0, size_of(head_read + children_read)
    old_enough = [task for task in tasks if task.open_seconds >= open_seconds]
    found, group = [], "none"
    for name, by_hands, by_size in (("hands_size", True, True), ("hands", True, False), ("size", False, True), ("all", False, False)):
        like = [task for task in old_enough if (not by_hands or (task.children_read > 0) == handed)
                and (not by_size or size_of(task.head_read + task.children_read) == size)][-RECENT_COUNT:]
        if len(like) >= MINIMUM_COUNT:
            found, group = like, name
            break
    return Factors(_factor(head_read, [(task.head_read, task.head_actual) for task in found]),
                   _factor(children_read, [(task.children_read, task.children_actual) for task in found]), len(found), group)


def _factor(own: float, like: list[tuple[float, float]]) -> float:
    if own <= 0 or not like:
        return 1.0
    return (PRIOR_READS * own + sum(actual for _, actual in like)) / (PRIOR_READS * own + sum(read for read, _ in like))
