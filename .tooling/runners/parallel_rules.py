"""Choose how many test files a runner runs at a time, from the machine's load line and the other runners' claims.

Called by held_parallel.py (run_bats.py, run_scripts.py) and heavy_admission.py, with values already read: this file
touches no file, state or command.
"""

from __future__ import annotations

#: The states of the machine's load line (load_line.py) that narrow what runs at once.
NARROW = "narrow"
STOP = "stop"


def half_of_cores(cores: int) -> int:
    """Half the CPUs, at least 1: what a `narrow` line leaves, of files at a time and of heavy runs that just began."""
    return max(1, cores // 2)


def choose_parallel(default: int, cores: int, line_state: str | None, claimed_by_others: int) -> int:
    """The files to run at a time: what the cores leave after the other runners' claims, also at most half the cores
    on a `narrow` line, and 1 on a `stop` line.

    `line_state` is None when the machine writes no load line. The result is never below 1 and never above
    `default`, so a runner never waits for a share: when the others hold every core it still runs one file.
    """
    if line_state == STOP:
        return 1
    if line_state == NARROW:
        default = min(default, half_of_cores(cores))
    return max(1, min(default, cores - claimed_by_others))
