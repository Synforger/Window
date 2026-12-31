"""One look at the backend: asks `/healthz`, judges, wakes the launchd job when it stood still, keeps the state, says what changed.

The first run that finds no answer goes on looking for a while, so that a short silence is written with its own length
and a restart of the backend as a restart.

Called by `__main__`. Says nothing while the backend keeps answering, so launchd's log does not fill up.
"""
from __future__ import annotations

import os
import time
from datetime import datetime

from backend.watchdog.health_probe import why_not_answering
from backend.watchdog.launchd_call import WakeResult, wake_job
from backend.watchdog.life_record import load_life
from backend.watchdog.state_store import load_state, save_state
from backend.watchdog.watch_config import WatchConfig
from backend.watchdog.watch_judgement import Transition, WatchStep, judge, restart_seconds, silence_start

# How often the first run of a silence looks again while the connection is refused.
RELOOK_EVERY_SEC = 0.25


def run_once(config: WatchConfig, *, now: float) -> Transition:
    """Look once at `now` (seconds since the epoch) and act on it. Returns what happened."""
    started = time.monotonic()
    state = load_state(config.state_file)
    reason = why_not_answering(config.url, timeout_sec=config.timeout_sec)
    step = judge(state, answered=reason is None, now=now, stall_sec=config.stall_sec)
    # Only the run that begins a silence: the later ones come at launchd's pace, so the wake is not put off again.
    if reason is not None and step.transition is Transition.STOPPED and state.is_empty:
        ended = _look_again(config, now=now, started=started, reason=reason)
        if ended is not None:
            return ended
    if step.state != state:
        save_state(config.state_file, step.state)
    if step.transition is Transition.KICK:
        result = wake_job(launchctl=config.launchctl, uid=os.getuid(), label=config.label)
        _say(config, now, _kick_line(step, result, reason))
    elif step.transition is not Transition.NONE:
        _say(config, now, _change_line(config, step, reason))
    return step.transition


def _look_again(config: WatchConfig, *, now: float, started: float, reason: str) -> Transition | None:
    """Look until the backend answers or the run has gone on for `relook_sec`. Says how the silence ended and returns
    what it was; `None` when it has not ended. `started` is the monotonic clock at `now`."""
    seen = None if config.life_file is None else load_life(config.life_file)
    if not _answers_before(config.url, deadline=started + config.relook_sec):
        return None
    answered_at = now + time.monotonic() - started
    life = None if config.life_file is None else load_life(config.life_file)
    restart = restart_seconds(life, first_look_at=now, answered_at=answered_at, restart_sec=config.restart_sec)
    if restart is not None:
        _say(config, now, f"restart: answering again {restart:.1f}s after the old process was told to stop "
                          f"(pid {life.previous_stop.pid} -> {life.pid})")
        return Transition.RESTARTED
    silent_sec = answered_at - silence_start(seen, first_look_at=now)
    _say(config, now, f"no answer for {silent_sec:.0f}s from {config.url} ({reason}), answering again")
    return Transition.RECOVERED_IN_RUN


def _answers_before(url: str, *, deadline: float) -> bool:
    """True as soon as `url` answers. Each look waits as long as is left, so a backend that stands still is heard the
    moment it is back."""
    while (left := deadline - time.monotonic()) > 0:
        time.sleep(min(RELOOK_EVERY_SEC, left))
        left = deadline - time.monotonic()
        if left > 0 and why_not_answering(url, timeout_sec=left) is None:
            return True
    return False


def _say(config: WatchConfig, now: float, message: str) -> None:
    stamp = datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds")
    print(f"{stamp} watchdog {config.label}: {message}", flush=True)


def _change_line(config: WatchConfig, step: WatchStep, reason: str | None) -> str:
    if step.transition is Transition.STOPPED:
        return f"no answer from {config.url} ({reason}), counting from now"
    if step.transition is Transition.RECOVERED_AFTER_KICK:
        return f"answering again {step.seconds:.0f}s after the wake"
    return f"answering again after {step.seconds:.0f}s without an answer"


def _kick_line(step: WatchStep, result: WakeResult, reason: str | None) -> str:
    verb = "woke" if result.was_loaded else "loaded"
    if result.exit_code == 0:
        outcome = verb
    else:
        outcome = f"failed to wake ({verb} was tried, exit {result.exit_code}: {result.detail})"
    return f"no answer for {step.seconds:.0f}s (last: {reason}); {outcome} with `{' '.join(result.command)}`"
