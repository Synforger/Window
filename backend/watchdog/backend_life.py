"""What the backend says about its own process: which one it is, when it was told to stop, and how the one before it
stopped. Held by life_record (which keeps it in a file) and by watch_judgement and watch_run (which read it).

All times are seconds since the epoch.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProcessStop:
    """The process `pid` took its stop signal at `at`."""

    pid: int
    at: float


@dataclass(frozen=True)
class BackendLife:
    """The backend process `pid`: `stopping_at` once it was told to stop, `previous_stop` when the process right before
    it was told to stop. `previous_stop` is `None` after a process that ended without being told to (a crash)."""

    pid: int
    stopping_at: float | None = None
    previous_stop: ProcessStop | None = None
