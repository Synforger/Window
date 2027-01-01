"""Continues the tabs the account hold stopped, when the operator asks (= `POST /accounts/{account}/continue`), and is
where every continue of a stopped tab ends (`continue_tab`, `release_tab`), which `hold_resume.py` uses too.

A stopped tab the client owes a message to carry on (`owes_carry_on`: it was asked to come to a break, or a usage limit
stopped it) is sent that message, which wakes it in the same conversation. A tab that had nothing left to do when it was
stopped is only released: its marks go, it sleeps on, and nothing is sent. The operator's continue is refused while a
stopped tab on the account has no account clear to run on (the account's own hold line, or for an account with a
fallback, both accounts at their lines), and while that is not known.

The marks and the debt are taken off and saved before the message is typed, so that neither a claude that came up
without taking it nor a backend stopped after the typing has it read or typed twice; a message that was not typed puts
the debt back, and the stop too while the tab still sleeps.

Used by `routes/account_hold.py`, `hold_resume.py`, `owed_launches.py`, `hold_patrol.py` and the account fallback.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from backend._common.state import SessionDef, save_sessions_meta, sessions_meta
from backend.account_hold.hold_envelope import continue_envelope
from backend.account_hold.hold_judgement import reached_line_pct
from backend.account_hold.hold_mail import clear_account_for
from backend.account_hold.hold_settings import read_rules
from backend.account_hold.hold_tabs import held_tabs
from backend.accounts.client_message import send_to_tab
from backend.accounts.tab_claim import claimed
from backend.usage.usage import read_all_rate_limits_tail

logger = logging.getLogger(__name__)

# The stopped tabs a continue could not type to and put the stop back on: the typing gives up before the start of a
# claude does, so such a tab may still come up, and then it was not a person who woke it. Memory only: after a restart of
# the backend it is read as one a person woke.
_unsent: set[str] = set()


class StillAtLine(Exception):
    """A stopped tab on the account has no account clear to run on, so the account's tabs are not continued."""

    def __init__(self, account: str, line_pct: int) -> None:
        super().__init__(f"the usage of {account} is still at {line_pct}% or more")
        self.account = account
        self.line_pct = line_pct


@dataclass(frozen=True)
class Continued:
    """The tabs a continue reached or released (their marks are off) and the tabs it did not: one still asleep keeps its
    mark (ask again), one that woke is sent the message by the patrol at a break."""
    continued: tuple[str, ...]
    failed: tuple[str, ...]


async def continue_account(account: str) -> Continued:
    """Continue every tab the account hold stopped on `account`. Raises `StillAtLine` while one of them has no account
    clear to run on. A tab that would carry on on another account is left to the patrol, which moves it there."""
    now = time.time()
    rules = read_rules()
    rows = read_all_rate_limits_tail()
    tabs = held_tabs(account)
    targets = {meta.id: clear_account_for(meta, rows, rules, now, for_messages=True) for meta in tabs}
    if any(target is None for target in targets.values()):
        rule = rules.get(account)
        raise StillAtLine(account, (reached_line_pct(rows, rule, now) if rule is not None else None) or 0)
    continued: list[str] = []
    failed: list[str] = []
    for meta in tabs:
        if targets[meta.id] != account:
            continue
        if not await continue_tab(meta.id, account):
            failed.append(meta.id)
            continue
        continued.append(meta.id)
        logger.info("account hold: continued session=%s account=%s", meta.id, account)
    return Continued(tuple(continued), tuple(failed))


def release_tab(meta: SessionDef) -> None:
    """Take the marks off a stopped tab that needs no message of the hold: it sleeps on and is sent nothing here."""
    meta.held_at = None
    meta.hold_asked_at = None
    forget_unsent(meta.id)
    save_sessions_meta()
    logger.info("account hold: released without a message session=%s cut_off=%d", meta.id, meta.lost is not None)


def is_unsent(session_id: str) -> bool:
    """Whether the stop of the tab was put back after a continue that typed nothing."""
    return session_id in _unsent


def forget_unsent(session_id: str) -> None:
    """Forget that a continue typed nothing to the tab: its stop is over, or a new one begins."""
    _unsent.discard(session_id)


async def continue_tab(session_id: str, account: str, *, stopped: bool = True) -> bool:
    """Carry one tab on: send the message that asks it to carry on when the client owes it one, or only release it
    when it was stopped with nothing left to do or is still to be told it was cut off (`lost_resume/`, whose message
    carries it on). `account` is the account the message names (= where the tab runs now); `stopped` is False for a tab
    that is not held: asked to come to a break and then not stopped, or moved to be carried on. True when the tab took
    the message, was released, or was continued by someone else meanwhile; False when it is being worked on by another
    feature or did not take the message. Then it is still owed it: a tab that still sleeps is stopped as before, so the
    next call tries again, and one that woke is sent it by the patrol at a break (`hold_resume.carry_on_owed`)."""
    with claimed(session_id) as mine:
        live = sessions_meta.get(session_id)
        if not mine or live is None:
            return False
        if stopped and live.held_at is None:
            return True                                              # continued meanwhile by the patrol or the operator
        if not live.owes_carry_on or live.lost is not None:
            release_tab(live)
            return True
        held_at = live.held_at
        live.held_at = None
        live.hold_asked_at = None
        live.owes_carry_on = False
        forget_unsent(session_id)
        save_sessions_meta()
        if (await send_to_tab(session_id, continue_envelope(account, stopped=stopped))).counts_as_sent:
            return True
        live.owes_carry_on = True
        if live.sleep is not None and held_at is not None:
            live.held_at = held_at
            _unsent.add(session_id)
        save_sessions_meta()
    return False
