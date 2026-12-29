"""Decides the machine's state against the load line from the state before and one measurement, for the load watch
(`load_watch.py`), the one place that decides it. Touches no file and runs no command.

The states (see `line_state.py`) and how each is entered and left. The CPU is read in cores; the 1-minute load
average decides nothing:

    stop     while the memory pressure is at `pressure_stop` or more, and only then: a machine whose CPU is full is slow,
             one that runs out of memory stands still
    narrow   entered when the machine's CPU (the tabs' own load plus the load outside the tabs) is at cores x
             `tab_ratio` or more but the machine is not at `stop`; left when the machine's CPU is under cores x
             `tab_exit_ratio`
    under    any other time

`stop` lies above `narrow`: a machine that leaves `stop` while its CPU is still at cores x `tab_exit_ratio` or more is
at `narrow`. `narrow` holds back how many heavy runs go at once and nothing else: a machine at work is there most of the
day, so nobody is told and nobody waits for it to end (`stops_heavy_runs`). A pressure that could not be read counts as
under `pressure_stop`. A machine without a settings file draws no line (the readers of the state stop nothing there
either), so it is always `under`.
"""
from __future__ import annotations

from dataclasses import dataclass

from backend.machine_load.line_config import LineConfig

UNDER, NARROW, STOP = "under", "narrow", "stop"


@dataclass(frozen=True)
class LineReading:
    """What one measurement says about the load: the core count, the tabs' own load and the load outside the tabs (both
    in cores) and the memory pressure level (None = unknown)."""
    cores: int
    tab_load: float
    outside_load: float
    pressure: int | None


def reading_of(machine: dict) -> LineReading:
    """The reading of a `machine_load` part (`machine_view.machine_view`)."""
    return LineReading(cores=machine["cores"], tab_load=machine["tab_load"], outside_load=machine["outside_load"],
                       pressure=machine["pressure"])


def next_state(previous: str, reading: LineReading, config: LineConfig, *, is_config_found: bool) -> str:
    """The state after `previous` (any other word than `narrow` or `stop`, such as `unknown`, counts as `under`) for
    `reading` under `config`; `under` when no settings file was read (see the module docstring)."""
    if not is_config_found:
        return UNDER
    line_in = reading.cores * config.tab_ratio
    line_out = reading.cores * config.tab_exit_ratio
    machine_load = reading.tab_load + reading.outside_load
    is_pressed = reading.pressure is not None and reading.pressure >= config.pressure_stop
    if is_pressed:
        return STOP
    if machine_load >= line_in:
        return NARROW
    if previous in (STOP, NARROW) and machine_load >= line_out:
        return NARROW
    return UNDER


def stops_heavy_runs(state: str) -> bool:
    """Whether no new heavy run may start at `state` (`stop` alone). Then owners are told of their long heavy bundles, no
    sleeping tab is woken, and the tabs that wait go on waiting."""
    return state == STOP
