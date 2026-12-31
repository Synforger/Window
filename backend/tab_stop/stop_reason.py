"""Why a tab stands still: the one place that answers it, for a row of Deck and for the message door. Blocking (the
record, the settings, the files of the data folder); callers on the event loop run it in a thread.

A stop on a passing API error is not among the answers: the client carries it on (`backend/error_resume/`).
"""
from __future__ import annotations

from dataclasses import dataclass

from backend._common.state import SessionDef, sessions_meta
from backend.error_resume.error_sensors import facts_of_tab
from backend.tab_stop.alert_judgement import login_key
from backend.tab_stop.alert_store import load_memory
from backend.tab_stop.stop_kinds import HOLD_LINE, USAGE_LIMIT, kind_of_error
from backend.tab_stop.tab_login import account_of_tab, read_logins


@dataclass(frozen=True)
class StopReason:
    """A stop of a tab: its kind (`stop_kinds`) and since when (unix seconds)."""
    kind: str
    since: float


def stop_of(meta: SessionDef) -> StopReason | None:
    """Why the tab stands still, None when it does not: the hold line, a usage limit, or an error no message gets past."""
    if meta.held_at is not None:
        return StopReason(HOLD_LINE, meta.held_at)
    facts = facts_of_tab(meta)
    if facts is None:
        return None
    if facts.limit_stop is not None:
        return StopReason(USAGE_LIMIT, facts.limit_stop.at)
    if facts.blocked_stop is not None:
        return StopReason(kind_of_error(facts.blocked_stop.error), facts.blocked_stop.at)
    return None


def stops() -> dict[str, StopReason]:
    """Every tab that stands still → why."""
    found = {tab: stop_of(meta) for tab, meta in list(sessions_meta.items())}
    return {tab: stop for tab, stop in found.items() if stop is not None}


def standing_login_stop(tab: str) -> StopReason | None:
    """The stop of the tab when it is its whole login's and that login has not worked since the operator was told, so
    that a message sent now would most likely meet it too. None otherwise."""
    meta = sessions_meta.get(tab)
    stop = stop_of(meta) if meta is not None else None
    if stop is None:
        return None
    login = read_logins().get(account_of_tab(meta), account_of_tab(meta))
    return stop if login_key(login, stop.kind) in load_memory().told else None
