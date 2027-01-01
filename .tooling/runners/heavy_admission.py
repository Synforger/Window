"""Decide whether a heavy run may start now, from values already read: this file touches no file, state or command.

Called by heavy_run.py. A run is let in when the memory has room (free and inactive memory of at least 3 GB and
memory-pressure level 1), when the machine's load line (load_line.py) does not hold it behind the live heavy runs, and
when no other heavy run was let in a moment ago, so the one that came first has taken its memory before the next reads
it. A `narrow` line holds it while the live heavy runs let in 10 minutes ago or less (one whose start cannot be read
counts as such) are as many as the CPUs or more; older ones are not counted, however many. A `stop`
line holds it while any heavy run is live. It also names the other machine a run may go to (`remote_machine`).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import NamedTuple

import memory_reading
import parallel_rules

#: Free and inactive memory a run needs to start, in GB.
MIN_FREE_GB = 3.0
#: The memory-pressure level of a machine that is not short of memory.
CALM_LEVEL = 1
#: Seconds after one heavy run was let in before the next may be: a started command takes its memory in that time.
SETTLE_SECONDS = 10.0
#: Minutes after a heavy run was let in during which a `narrow` line counts it.
YOUNG_RUN_MINUTES = 10
WAIT_MEMORY = "memory"
WAIT_LINE = "line"
WAIT_SETTLE = "settle"
WAIT_REASONS = (WAIT_MEMORY, WAIT_LINE, WAIT_SETTLE)
CI_FALSE_WORDS = frozenset({"", "0", "false", "no"})
WHERE_LOCAL = "local"
WHERE_AUTO = "auto"
#: Seconds a run waits for this machine before it tries the other one, when `--where` is `auto`.
REMOTE_AFTER_SECONDS = 60.0


class LiveRun(NamedTuple):
    """Another heavy run that is live: its label, the seconds since it was let in, and the seconds its time limit
    leaves it (each None when not readable; no limit leaves none to read)."""

    label: str
    age_seconds: float | None
    left_seconds: float | None = None


def skip_reason(platform_root: str, ci: str, is_macos: bool, has_reading_override: bool) -> str | None:
    """Why a command runs as it is, with no waiting; None when it goes through the gate.

    There is no gate without a platform folder (the machine is not set up for it), in CI (the runner is a machine of
    its own) and where memory cannot be read (not macOS, unless a test names a reading).
    """
    if not platform_root:
        return "no platform folder"
    if ci.strip().lower() not in CI_FALSE_WORDS:
        return "CI"
    if not is_macos and not has_reading_override:
        return "not macOS"
    return None


def heavy_runs(documents: list[dict[str, object]]) -> list[dict[str, object]]:
    """The claims that heavy_run.py wrote, among all the live claims: those with a label."""
    return [document for document in documents if document.get("label")]


def seconds_since_last_entry(documents: list[dict[str, object]], now: datetime) -> float | None:
    """Seconds since the latest heavy run was let in, or None when none is live or none has a readable time."""
    times = [_entered_at(document) for document in heavy_runs(documents)]
    entered = [time for time in times if time is not None]
    return (now - max(entered)).total_seconds() if entered else None


def line_holders(line_state: str | None, documents: list[dict[str, object]], cores: int,
                 now: datetime) -> list[LiveRun]:
    """The other heavy runs the load line makes a run wait for; empty when the line does not hold it.

    `line_state` is None when the machine writes no load line, and `documents` are the live claims of the others. A
    `stop` line names every live heavy run. A `narrow` one names those let in `YOUNG_RUN_MINUTES` ago or less, once they
    are as many as the CPUs: more at once gain nothing, and fewer make a short run wait far longer than the slower CPU
    would cost it. The memory conditions guard the amount of work, and the settle time spaces the starts.
    """
    if line_state not in (parallel_rules.NARROW, parallel_rules.STOP):
        return []
    runs = [_live_run(document, now) for document in heavy_runs(documents)]
    if line_state == parallel_rules.STOP:
        return runs
    young = [run for run in runs if run.age_seconds is None or run.age_seconds <= YOUNG_RUN_MINUTES * 60]
    return young if len(young) >= cores else []


def waiting_reason(reading: memory_reading.MemoryReading, holders: Sequence[LiveRun],
                   seconds_since_entry: float | None, *, settle_seconds: float = SETTLE_SECONDS) -> str | None:
    """Why a run waits (`memory`, `line` or `settle`), or None when it may start.

    `holders` are the runs the load line waits for (`line_holders`); `seconds_since_entry` is that of the other heavy
    runs.
    """
    if reading.free_gb < MIN_FREE_GB or reading.level != CALM_LEVEL:
        return WAIT_MEMORY
    if holders:
        return WAIT_LINE
    if seconds_since_entry is not None and seconds_since_entry < settle_seconds:
        return WAIT_SETTLE
    return None


def remote_machine(where: str, this_machine: str | None, peers: list[str]) -> str | None:
    """The machine a run goes to: the one `where` names, or with `auto` the only other machine; None to run here.

    `where` is `local`, `auto` or a machine's name; a name that is this machine's own is no other machine.
    """
    if where == WHERE_LOCAL:
        return None
    if where == WHERE_AUTO:
        others = [peer for peer in peers if peer != this_machine]
        return others[0] if len(others) == 1 else None
    return None if where == this_machine else where


def _entered_at(document: dict[str, object]) -> datetime | None:
    """When a claim's run was let in, or None when it holds no time with a zone."""
    try:
        entered = datetime.fromisoformat(str(document["started"]))
    except (KeyError, ValueError):
        return None
    return entered if entered.tzinfo else None


def _live_run(document: dict[str, object], now: datetime) -> LiveRun:
    """A heavy run's claim as the label and age the load line's rule reads."""
    entered = _entered_at(document)
    age = None if entered is None else max(0.0, (now - entered).total_seconds())
    limit = document.get("limit_minutes")
    left = max(0.0, limit * 60 - age) if isinstance(limit, (int, float)) and age is not None else None
    return LiveRun(str(document["label"]), age, left)
