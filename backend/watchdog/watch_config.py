"""What one run of the watchdog is told: where to look, what to wake, and how long is too long. Held by watch_args and watch_run."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

# A backend that has not answered for this long is read as standing still, and a backend just woken is let alone for as
# long (a start that is not over is not a stall). launchd counts its interval (30 s) from the end of a run, so while the
# backend is silent the looks are 40 s apart (30 s + the timeout): the silence is first seen up to 30 s after the
# backend stood still, the fourth silent look wakes it, and the wake lands within about 160 s of the stall (measured
# with real launchd and a frozen stand-in), up to `relook_sec` later since the first run goes on looking. The backend
# takes about a minute to come up on the slowest machine measured.
STALL_SEC_DEFAULT = 120.0
# One answer is waited for this long; the backend answers in a few milliseconds when it is well.
TIMEOUT_SEC_DEFAULT = 10.0
# A restart that answers again within this long is written as a restart; a longer one as no answer. Measured: 1.7-2.3 s
# from the stop signal to the new process.
RESTART_SEC_DEFAULT = 10.0
# How long the first run of a silence goes on looking, in answer timeouts: 20 s by default, over `RESTART_SEC_DEFAULT`
# and under launchd's interval of 30 s.
RELOOK_TIMEOUTS = 2
LAUNCHCTL_DEFAULT = "/bin/launchctl"


@dataclass(frozen=True)
class WatchConfig:
    """The place to look (`url`), the launchd job to wake (`label`), where the state is kept, and the times.

    `life_file` is the backend's record of its own process; without one no silence is read as a restart."""

    url: str
    label: str
    state_file: Path
    launchctl: str = LAUNCHCTL_DEFAULT
    stall_sec: float = STALL_SEC_DEFAULT
    timeout_sec: float = TIMEOUT_SEC_DEFAULT
    restart_sec: float = RESTART_SEC_DEFAULT
    life_file: Path | None = None

    @property
    def relook_sec(self) -> float:
        """How long after its start the first run of a silence goes on looking."""
        return RELOOK_TIMEOUTS * self.timeout_sec
