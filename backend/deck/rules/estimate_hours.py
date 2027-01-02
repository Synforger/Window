"""The hours a task is likely to take, from the hours its tab reads it at and how far the readings of done tasks were off: the read times
(3 × read + the actuals) ÷ (3 × read + the reads) of the newest done tasks like it. Like it: handed to a child tab or not, and a read
of about the same size. A task that has been open for a while is held only against tasks that stayed open at least as long, since one
that stays is a larger one. Pure. Used by `service/estimate_read_service.py` and `service/estimate_sample_service.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

# What `Item.estimate_source` says: the done tasks, a tab that gave its reason, or the operator's own hand.
SOURCE_RECORDS = "records"
SOURCE_TAB = "tab"
SOURCE_OPERATOR = "operator"
# How many reads of the row's own size hold its factor near 1.
PRIOR_READS = 3
RECENT_COUNT = 60
MINIMUM_COUNT = 10
# The reads, in hours, that part a small task from a middle one and a middle one from a large one.
SIZE_EDGES = (0.5, 1.5)
HOURS_DIGITS = 2
HOURS_FLOOR = 0.01


@dataclass(frozen=True, slots=True)
class DoneHours:
    """One done task: whether it was handed to a child, what it was read at and what it took (hours), how long it was open (seconds)."""

    handed: bool
    read: float
    actual: float
    open_seconds: float
    done_at: str


@dataclass(frozen=True, slots=True)
class Corrected:
    """`group` is which done tasks spoke: `hands_size`, `hands`, `size`, `all`, or `none` where fewer than ten could."""

    hours: float
    factor: float
    count: int
    group: str


def size_of(read: float) -> int:
    return sum(read >= edge for edge in SIZE_EDGES)


def corrected(tasks: Sequence[DoneHours], read: float, handed: bool, open_seconds: float) -> Corrected:
    """`read` with the error of the done tasks like it. `tasks` are oldest first; `open_seconds` is how long the row has been open."""
    old_enough = [task for task in tasks if task.open_seconds >= open_seconds]
    found, group = [], "none"
    for name, by_hands, by_size in (("hands_size", True, True), ("hands", True, False), ("size", False, True), ("all", False, False)):
        like = [task for task in old_enough
                if (not by_hands or task.handed == handed) and (not by_size or size_of(task.read) == size_of(read))][-RECENT_COUNT:]
        if len(like) >= MINIMUM_COUNT:
            found, group = like, name
            break
    if read <= 0:
        return Corrected(read, 1.0, len(found), group)
    factor = 1.0
    if found:
        factor = (PRIOR_READS * read + sum(task.actual for task in found)) / (PRIOR_READS * read + sum(task.read for task in found))
    return Corrected(max(round(read * factor, HOURS_DIGITS), HOURS_FLOOR), factor, len(found), group)
