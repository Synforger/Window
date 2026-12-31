"""Whether a tab goes on by itself, from what was read of it. Pure. The conditions are the sleep's
(`sleep/sleep_judgement.py`), so a wake-up or a cron job is booked here exactly when it is there; one thing differs: a
command that has run longer than `COMMAND_COUNTS_SEC` no longer shows the tab at work. The sleep, the account move and
the rollover still count it, since ending the claude would end the command. Used by `work_sensors.py`."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from enum import Enum

from backend._common.tab_id import TAB_ID_PREFIX
from backend.sleep.sleep_judgement import (
    AWAITING_TOOL_RESULT,
    CRON_SCHEDULED,
    NOT_QUIET,
    PROCESSES_RUNNING,
    TURN_OPEN,
    WAKEUP_SCHEDULED,
    SleepFacts,
    foreign_processes,
    judge,
)

# How long a command under a claude shows its tab at work, counted from the start of the command.
COMMAND_COUNTS_SEC = 2 * 60 * 60
# The conditions of the sleep that show a tab at work.
_WORKING = frozenset({TURN_OPEN, AWAITING_TOOL_RESULT, PROCESSES_RUNNING, WAKEUP_SCHEDULED, CRON_SCHEDULED})


class WorkState(Enum):
    """WORKING: it answers, waits for a tool, runs a command not older than `COMMAND_COUNTS_SEC`, or has a wake-up or a
    cron job ahead. IDLE: a tab of this machine that does none of those (asleep, no claude, closed, at a break).
    UNKNOWN: a tab of another machine."""
    WORKING = "working"
    IDLE = "idle"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class WorkReading:
    """One tab: what it does, and whether it did something within the minutes asked about."""
    state: WorkState
    recent: bool = False


def local_tab_id(tab_id: str, machine_name: str) -> str | None:
    """The id of the tab on this machine, None for a tab of another one. A tab of another machine is named with that
    machine in front (`<machine>:ses_…`); this machine's own name in front is taken off."""
    machine, separator, bare = tab_id.partition(":")
    if not separator or not bare.startswith(TAB_ID_PREFIX):
        return tab_id
    return bare if machine == machine_name else None


def judge_work(facts: SleepFacts, recent_minutes: float, now: float) -> WorkReading:
    """What the tab of `facts`, all of them read, does at `now` (unix seconds). A turn that a usage limit stopped is not
    an answer."""
    if facts.claude_unknown:
        return WorkReading(WorkState.UNKNOWN)
    if facts.processes is not None:
        fresh = tuple(node for node in facts.processes
                      if node.started_at is None or now - node.started_at <= COMMAND_COUNTS_SEC)
        facts = dataclasses.replace(facts, foreign_processes=foreign_processes(fresh))
    unmet = set(judge(facts, recent_minutes, stopped_by_limit=bool(facts.ends_in_limit_stop)))
    return WorkReading(state=WorkState.WORKING if unmet & _WORKING else WorkState.IDLE, recent=NOT_QUIET in unmet)
