"""One look at the backend: asks `/healthz`, judges, wakes the launchd job when it stood still, keeps the state, says what changed.

Called by `__main__`. Says nothing while the backend keeps answering, so launchd's log does not fill up.
"""
from __future__ import annotations

import os
from datetime import datetime

from backend.watchdog.health_probe import why_not_answering
from backend.watchdog.launchd_call import WakeResult, wake_job
from backend.watchdog.state_store import load_state, save_state
from backend.watchdog.watch_config import WatchConfig
from backend.watchdog.watch_judgement import Transition, WatchStep, judge


def run_once(config: WatchConfig, *, now: float) -> Transition:
    """Look once at `now` (seconds since the epoch) and act on it. Returns what happened."""
    state = load_state(config.state_file)
    reason = why_not_answering(config.url, timeout_sec=config.timeout_sec)
    step = judge(state, answered=reason is None, now=now, stall_sec=config.stall_sec)
    if step.state != state:
        save_state(config.state_file, step.state)
    if step.transition is Transition.KICK:
        result = wake_job(launchctl=config.launchctl, uid=os.getuid(), label=config.label)
        _say(config, now, _kick_line(step, result, reason))
    elif step.transition is not Transition.NONE:
        _say(config, now, _change_line(config, step, reason))
    return step.transition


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
