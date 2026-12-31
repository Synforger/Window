"""The patrol of the stops nothing carries on: looks over the tabs on the rollover's interval, tells the operator by a
push (once for each login, see `alert_judgement.py`) and tells the tab whose message met the stop. See
`docs/reference/tab-stops.md`.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid

from fastapi import HTTPException

from backend._common.state import sessions_meta
from backend.error_resume.error_sensors import facts_of_tab
from backend.push.push import broadcast_push, notification_title_for
from backend.rollover.rollover import TICK_SEC
from backend.tab_stop.alert_judgement import AnsweredTab, BlockedTab, Verdict, judge
from backend.tab_stop.alert_store import load_memory, save_memory
from backend.tab_stop.alert_words import push_body, push_title, stop_notice
from backend.tab_stop.stop_kinds import kind_of_error
from backend.tab_stop.tab_login import account_name, account_of_tab, read_logins

logger = logging.getLogger(__name__)


async def tell_operator(title: str, body: str, *, url: str | None = None) -> None:
    """The one outlet of what the operator is told about a stop or a login: a push to every subscribed device. It names
    no tab to the push, so that neither a screen left open on the tab nor the tab's own notification mode swallows it."""
    await broadcast_push(body, title, None, url=url)


def _look_over_tabs() -> tuple[list[BlockedTab], list[AnsweredTab]]:
    logins = read_logins()
    blocked: list[BlockedTab] = []
    answered: list[AnsweredTab] = []
    for tab, meta in list(sessions_meta.items()):
        facts = facts_of_tab(meta)
        if facts is None:
            continue
        account = account_of_tab(meta)
        login = logins.get(account, account)
        if facts.last_ok_turn_at is not None:
            answered.append(AnsweredTab(tab, login, facts.last_ok_turn_at))
        stop = facts.blocked_stop
        if stop is None:
            continue
        other = sessions_meta.get(facts.turn_sender)
        sender_login = "" if other is None else logins.get(account_of_tab(other), account_of_tab(other))
        blocked.append(BlockedTab(tab=tab, account=account, login=login, kind=kind_of_error(stop.error), stop=stop.uuid,
                                  at=stop.at, sender=facts.turn_sender, sender_login=sender_login))
    return blocked, answered


def _decide(now: float) -> Verdict:
    """Look, judge and remember. What is told is saved before it is told (write-ahead), so that a backend stopped while
    telling does not tell it twice."""
    blocked, answered = _look_over_tabs()
    memory = load_memory()
    verdict = judge(blocked, answered, memory, now)
    if verdict.memory != memory:
        save_memory(verdict.memory)
    return verdict


async def _tell_sender(blocked: BlockedTab) -> None:
    """Send the sender a message in the stopped tab's name, the way that tab would answer it (a tab of another machine
    included, past the same checks as any message)."""
    # Imported here: the message door reads this package.
    from backend.routes.agent_messages import deliver_agent_message  # noqa: PLC0415
    try:
        await deliver_agent_message(blocked.sender, stop_notice(blocked.tab, blocked.kind), message_id=uuid.uuid4().hex,
                                    sender=blocked.tab, hands_work=False)
    except HTTPException as error:
        logger.info("tab stop: the sender was not told session=%s sender=%s: %s", blocked.tab, blocked.sender,
                    error.detail)
        return
    except Exception:       # one sender that cannot be told must not keep the others from it
        logger.exception("tab stop: the sender was not told session=%s sender=%s", blocked.tab, blocked.sender)
        return
    logger.info("tab stop: told the sender session=%s sender=%s kind=%s", blocked.tab, blocked.sender, blocked.kind)


async def tick(now: float | None = None) -> list[str]:
    """Look over every tab once. → the tabs the operator was told about."""
    verdict = await asyncio.to_thread(_decide, time.time() if now is None else now)
    for blocked in verdict.operator:
        if blocked.tab not in sessions_meta:       # closed since it was looked at
            continue
        body = push_body(blocked.kind, account_name(blocked.account), notification_title_for(blocked.tab))
        await tell_operator(push_title(blocked.kind), body, url=f"/?ses={blocked.tab}")
        logger.info("tab stop: told the operator session=%s account=%s kind=%s stop=%s", blocked.tab, blocked.account,
                    blocked.kind, blocked.stop)
    for blocked in verdict.senders:
        await _tell_sender(blocked)
    return [blocked.tab for blocked in verdict.operator]


async def alert_loop(interval_sec: float = TICK_SEC) -> None:
    """Look over the tabs every `interval_sec` (= the rollover's interval)."""
    logger.info("tab stop loop started (interval=%ds)", interval_sec)
    try:
        while True:
            await asyncio.sleep(interval_sec)
            try:
                await tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("tab stop loop iteration failed")
    except asyncio.CancelledError:
        logger.info("tab stop loop cancelled")
        raise
