"""Decides, from one look at the backend and what was remembered, what the watchdog does now. Pure: no clock, file or command.

Called by watch_run. The times come in as arguments so a test does not wait for them.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, replace

from backend.watchdog.backend_life import BackendLife
from backend.watchdog.watch_state import WatchState


class Transition(enum.Enum):
    """What happened in this run that is worth a line: nothing, the first silence, a wake, or the first answer after one.

    `RESTARTED` and `RECOVERED_IN_RUN` are a silence that began and ended within one run: a restart of the backend, and
    any other."""

    NONE = "none"
    STOPPED = "stopped"
    KICK = "kick"
    RECOVERED = "recovered"
    RECOVERED_AFTER_KICK = "recovered_after_kick"
    RESTARTED = "restarted"
    RECOVERED_IN_RUN = "recovered_in_run"


@dataclass(frozen=True)
class WatchStep:
    """The state to keep, the transition, and the seconds it covers (the silence before a wake, a recovery or a stop)."""

    state: WatchState
    transition: Transition
    seconds: float = 0.0


def judge(state: WatchState, *, answered: bool, now: float, stall_sec: float) -> WatchStep:
    """One step. An answer ends any silence; no answer starts one, and one that lasts `stall_sec` is a wake.

    While a woken backend is still starting (less than `stall_sec` after the wake) no answer is no silence at all."""
    if answered:
        return _answered(state, now=now)
    if _is_starting(state, now=now, stall_sec=stall_sec):
        return WatchStep(state, Transition.NONE)
    if state.stalled_since is None or state.stalled_since > now:
        return WatchStep(replace(state, stalled_since=now), _first_silence(state))
    silent_sec = now - state.stalled_since
    if silent_sec >= stall_sec:
        return WatchStep(WatchState(stalled_since=None, kicked_at=now), Transition.KICK, silent_sec)
    return WatchStep(state, Transition.NONE, silent_sec)


def restart_seconds(
        life: BackendLife | None, *, first_look_at: float, answered_at: float, restart_sec: float) -> float | None:
    """How long a restart took, from the old process's stop signal to the answer; `None` when what was seen is not one.

    A restart is what the backend's own record says it is: the process that answers came after one that was told to
    stop. It must also be over within `restart_sec`, counted from the stop signal and from the first look without an
    answer, whichever is earlier: a longer one is a backend that does not answer, and so is one that stood still before
    it took the signal, or long after a restart whose record is still there."""
    if life is None or life.previous_stop is None or life.previous_stop.at > answered_at:
        return None
    stopped_at = life.previous_stop.at
    if answered_at - min(stopped_at, first_look_at) > restart_sec:
        return None
    return answered_at - stopped_at


def silence_start(seen: BackendLife | None, *, first_look_at: float) -> float:
    """Where a silence that ended within the run is counted from: the stop signal when the first look without an answer
    found the process stopping (`seen` is the record read then), else that look itself."""
    if seen is None or seen.stopping_at is None:
        return first_look_at
    return min(seen.stopping_at, first_look_at)


def _answered(state: WatchState, *, now: float) -> WatchStep:
    if state.stalled_since is not None:
        return WatchStep(WatchState(), Transition.RECOVERED, max(now - state.stalled_since, 0.0))
    if state.kicked_at is not None:
        return WatchStep(WatchState(), Transition.RECOVERED_AFTER_KICK, max(now - state.kicked_at, 0.0))
    return WatchStep(state, Transition.NONE)


def _first_silence(state: WatchState) -> Transition:
    """A silence remembered from a clock that ran ahead is begun again without a line; a new one is announced."""
    return Transition.NONE if state.stalled_since is not None else Transition.STOPPED


def _is_starting(state: WatchState, *, now: float, stall_sec: float) -> bool:
    return state.kicked_at is not None and 0 <= now - state.kicked_at < stall_sec
