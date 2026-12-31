"""What a conversation booked to be started again by, and whether a booking is over: the wake-up of `ScheduleWakeup`
and the jobs of `CronCreate`. Pure: it reads blocks and rows it is given. Used by `record_facts.py`, which folds them
from a record.

The rules are Claude Code's own (https://code.claude.com/docs/en/scheduled-tasks, "Limitations" and "When a recurring
task expires"):
- a wake-up is gone with the claude that booked it: a claude started again does not have it
- a cron job comes back when its conversation is resumed, unless it is a one-shot job whose time has passed or a
  recurring one that has expired

A booking that cannot be read (a field is missing, the cron expression does not parse) is never over.
"""
from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass

from backend.jsonl.jsonl_predicates import blocks_text
from backend.sleep.cron_times import first_fire_after

# How long past its time a booking still counts: it fires on a whole minute, so 5 times that granularity.
FIRE_GRACE_SEC = 5 * 60
_DAY_SEC = 24 * 60 * 60
# How long a recurring job lives. Jobs made by a Claude Code before `LONG_LIFE_VERSION` keep the shorter life.
RECURRING_LIFE_SEC = 30 * _DAY_SEC
EARLY_RECURRING_LIFE_SEC = 7 * _DAY_SEC
LONG_LIFE_VERSION = (2, 1, 330)
# The words of `CronCreate`'s result, which name the id that `CronDelete` takes.
_CREATED = re.compile(r"Scheduled (?:one-shot task|recurring job) (\w+)")
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True)
class Wakeup:
    """One `ScheduleWakeup` call: when it was made (unix seconds) and the delay it asked for, None when unreadable."""
    booked_at: float
    delay_sec: float | None


@dataclass(frozen=True)
class CronJob:
    """One `CronCreate` call: its tool call, its expression ("" when unreadable), whether it recurs (None when
    unreadable), when it was made (unix seconds, None when the row has no time), how long it lives if it recurs, and
    the job id its result named ("" until read)."""
    call_id: str
    expression: str
    recurring: bool | None
    booked_at: float | None
    life_sec: int
    job_id: str = ""


def wakeup_of(tool_input: dict, at: float) -> Wakeup:
    """The wake-up a `ScheduleWakeup` call made at `at` books."""
    delay = tool_input.get("delaySeconds")
    readable = isinstance(delay, (int, float)) and not isinstance(delay, bool)
    return Wakeup(booked_at=at, delay_sec=float(delay) if readable else None)


def cron_job_of(call_id: str, tool_input: dict, at: float | None, version: object) -> CronJob:
    """The job a `CronCreate` call made at `at`, by the Claude Code of `version`, books. A job recurs unless the call
    says it does not."""
    expression = tool_input.get("cron")
    recurring = tool_input.get("recurring", True)
    return CronJob(call_id=call_id, expression=expression if isinstance(expression, str) else "",
                   recurring=recurring if isinstance(recurring, bool) else None, booked_at=at,
                   life_sec=_life_of(version))


def with_job_ids(jobs: tuple[CronJob, ...], row: dict) -> tuple[CronJob, ...]:
    """`jobs`, each whose `CronCreate` result is in the user row `row` given the job id the result names."""
    content = (row.get("message") or {}).get("content")
    if not isinstance(content, list):
        return jobs
    results = {block.get("tool_use_id"): block.get("content") for block in content
               if isinstance(block, dict) and block.get("type") == "tool_result"}
    named = []
    for job in jobs:
        found = _CREATED.match(blocks_text(results[job.call_id])) if not job.job_id and job.call_id in results else None
        named.append(dataclasses.replace(job, job_id=found.group(1)) if found else job)
    return tuple(named)


def without_cron_job(jobs: tuple[CronJob, ...], job_id: object) -> tuple[CronJob, ...]:
    """`jobs` after a `CronDelete` of `job_id`: without the job of that id; when none has it, without the oldest whose
    id was not read; when every id was read and none is it, all of them."""
    for wanted in (job_id, ""):
        for index, job in enumerate(jobs):
            if job.job_id == wanted:
                return jobs[:index] + jobs[index + 1:]
    return jobs


def is_wakeup_over(wakeup: Wakeup, now: float, claude_started_at: float) -> bool:
    """Whether the wake-up will not come: the claude now running started after it was booked, or its time is past."""
    if wakeup.booked_at < claude_started_at:
        return True
    return wakeup.delay_sec is not None and now > wakeup.booked_at + wakeup.delay_sec + FIRE_GRACE_SEC


def is_cron_job_over(job: CronJob, now: float) -> bool:
    """Whether the job will not fire again: a one-shot job whose time is past, a recurring one that expired. A claude
    started again does not end a job, since resuming the conversation brings it back."""
    if job.booked_at is None or job.recurring is None:
        return False
    first_fire = first_fire_after(job.expression, job.booked_at)
    if first_fire is None:
        return False
    end = job.booked_at + job.life_sec if job.recurring else first_fire
    return now > end + FIRE_GRACE_SEC


def _life_of(version: object) -> int:
    """The life of a recurring job made by the Claude Code of `version`; the longer one when it cannot be read."""
    found = _VERSION.match(version) if isinstance(version, str) else None
    early = found is not None and tuple(int(part) for part in found.groups()) < LONG_LIFE_VERSION
    return EARLY_RECURRING_LIFE_SEC if early else RECURRING_LIFE_SEC
