"""Warns the operator, once for each login, that a stored login is about to end. It is handed what the status command of
Claude Code printed for each account (`expiry_patrol.py` runs it) and runs no command itself. That text names the
account's mail address: only the state and the day are logged or kept.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from datetime import date

from backend.tab_stop.alert_patrol import tell_operator
from backend.tab_stop.alert_store import load_told_expiry, save_told_expiry
from backend.tab_stop.alert_words import EXPIRY_TITLE, expiry_body
from backend.tab_stop.expiry_judgement import BETWEEN, SignInEnd, judge_expiry, sign_in_end
from backend.tab_stop.tab_login import account_name, read_logins

logger = logging.getLogger(__name__)


def _decide(outputs: Mapping[str, str], today: date) -> dict[str, tuple[str, SignInEnd]]:
    """Each login to warn about → the account to name it by, and its end. Saved before it is told (write-ahead)."""
    logins = read_logins()
    ends: dict[str, SignInEnd | None] = {}
    accounts: dict[str, str] = {}
    for account, output in outputs.items():
        login = logins.get(account, account)
        end = sign_in_end(output)
        logger.info("tab stop: login end account=%s state=%s latest=%s", account, end.state if end else "none",
                    end.latest if end else None)
        if end is not None or login not in ends:
            ends[login], accounts[login] = end, account
    told = load_told_expiry()
    due, held = judge_expiry(ends, told, today)
    if held != told:
        save_told_expiry(held)
    return {login: (accounts[login], end) for login, end in due.items()}


async def tell_expiry(outputs: Mapping[str, str], now: float) -> list[str]:
    """`outputs`: account → the status text printed for it. → the accounts the operator was warned about."""
    due = await asyncio.to_thread(_decide, outputs, date.fromtimestamp(now))
    for account, end in due.values():
        await tell_operator(EXPIRY_TITLE, expiry_body(account_name(account),
                                                      end.earliest if end.state == BETWEEN else None))
        logger.info("tab stop: warned that a login ends account=%s state=%s latest=%s", account, end.state, end.latest)
    return [account for account, _end in due.values()]
