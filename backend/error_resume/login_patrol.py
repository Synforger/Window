"""The login resume: for the tabs a lapsed login stopped, sees whether the login of their config folder is back and, when
it is, types one message to carry on into one of them. The error resume's loop calls it (`error_patrol.py`). See
`docs/reference/error-resume.md`.

At most one tab is typed to in a look, the one with the newest error first, since a tab woken from a long wait writes its
whole cache again. The judgement is `login_judgement.py`. A tab found due is claimed, and read and judged again inside
the claim, the usage included. A sleeping tab, or a tab with no claude, that is to be reopened on another account is
moved there first (`carry_on_move.py`), which starts its claude: the look ends there, typed or not. The message is marked
in the tab's definition before it is typed (write-ahead).

Nothing is asked of Claude Code while no tab stands at a login error.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, replace

from backend._common.state import LoginResumeMark, SessionDef, save_sessions_meta, sessions_meta
from backend.accounts.client_message import send_to_tab
from backend.accounts.tab_claim import claimed
from backend.error_resume.carry_on_move import CarryOnMove, is_left_to_type, move_to_carry_on
from backend.error_resume.error_envelope import login_resume_envelope
from backend.error_resume.login_judgement import SEND, FolderLogin, TabState, is_target, judge, met_login_again
from backend.error_resume.login_sensors import LoginStop, answered_at, standing_login_stops, stop_of_tab, tab_state
from backend.sleep.record_facts import ErrorStop
from backend.tab_stop.login_status import folder_of, login_of
from backend.tab_stop.tab_login import account_of_tab
from backend.terminal.receipt import Stage

logger = logging.getLogger(__name__)

# The tabs that could not be typed to, put behind the others so that one tab that cannot be started does not keep the
# rest waiting. Memory only.
_not_typed: set[str] = set()


def _note_failed(standing: list[LoginStop]) -> None:
    """Mark the messages after which a tab of their folder met the login error again."""
    stop_times: dict[str, list[float]] = {}
    for item in standing:
        stop_times.setdefault(folder_of(account_of_tab(item.meta)), []).append(item.stop.at)
    changed = False
    for meta in list(sessions_meta.values()):
        sent = meta.login_resumed
        if sent is not None and not sent.failed and met_login_again(sent, stop_times.get(sent.folder, ())):
            meta.login_resumed = replace(sent, failed=True)
            changed = True
            logger.info("login resume: the sign-in did not hold session=%s stop=%s", meta.id, sent.stop)
    if changed:
        save_sessions_meta()


def _sent_in(folder: str) -> list[tuple[LoginResumeMark, float | None]]:
    """The last message to each tab of the folder, with when the newest turn it got an answer on began. Blocking."""
    return [(meta.login_resumed, answered_at(meta)) for meta in list(sessions_meta.values())
            if meta.login_resumed is not None and meta.login_resumed.folder == folder]


@dataclass(frozen=True)
class _Due:
    """A tab due now: the stop to carry on, and the sign-in and config folder it would answer on."""
    stop: ErrorStop
    login: FolderLogin
    folder: str


async def _judge(meta: SessionDef) -> _Due | None:
    """What to carry the tab on with when it is due now; None when it is not."""
    stop = await asyncio.to_thread(stop_of_tab, meta)
    now = time.time()
    if not is_target(stop, TabState(), now):
        return None             # not the stop's kind or too old: nothing is read about the tab
    tab = await asyncio.to_thread(tab_state, meta, now)
    if not is_target(stop, tab, now) or tab.account is None:
        return None             # the login is not asked about for a stop that would not be carried on anyway
    login = await login_of(tab.account, now)
    folder = folder_of(tab.account)
    answer = judge(stop=stop, tab=tab, login=login, folder=folder, sent=meta.login_resumed,
                   folder_sent=await asyncio.to_thread(_sent_in, folder), now=now)
    return _Due(stop, login, folder) if answer == SEND else None


async def _judge_moved(meta: SessionDef, stop: ErrorStop) -> _Due | None:
    """`_judge` for a tab just moved to be carried on. The stop is the one found before the move, the login is that of
    the account the tab is on now, and the screen is not read: the claude the move started is waited for by the typing.
    A tab that is not to be typed to on that login owes nothing: a later look reads it as any other."""
    if not await is_left_to_type(meta):
        return None
    now = time.time()
    account = account_of_tab(meta)
    login = await login_of(account, now)
    folder = folder_of(account)
    answer = judge(stop=stop, tab=TabState(account=account), login=login, folder=folder, sent=meta.login_resumed,
                   folder_sent=await asyncio.to_thread(_sent_in, folder), now=now)
    if answer == SEND:
        return _Due(stop, login, folder)
    meta.owes_carry_on = False
    save_sessions_meta()
    return None


async def _send(meta: SessionDef, due: _Due, *, moved: bool) -> Stage:
    """Type the message to carry on. The mark is written and saved before the typing, so that a backend killed while it
    types does not send it again; a message that did not reach the tab takes the mark back. A message the tab is owed
    (`owes_carry_on`) is this one: the debt goes with the mark and comes back when nothing was typed. A tab that was
    `moved` to be typed to keeps the mark: the account hold has the message from then on."""
    before = meta.login_resumed
    owed = meta.owes_carry_on
    meta.login_resumed = LoginResumeMark(stop=due.stop.uuid, expires_at=due.login.expires_at, folder=due.folder,
                                         at=time.time())
    meta.owes_carry_on = False
    save_sessions_meta()
    stage = await send_to_tab(meta.id, login_resume_envelope(due.stop))
    if not stage.counts_as_sent:
        meta.owes_carry_on = meta.owes_carry_on or owed
        if not moved:
            meta.login_resumed = before
        save_sessions_meta()
    logger.info("login resume: session=%s stop=%s asleep=%d sent=%s", meta.id, due.stop.uuid, meta.sleep is not None,
                stage.value)
    return stage


async def tick() -> str | None:
    """Look over the tabs once. → the tab told to carry on."""
    standing = await asyncio.to_thread(standing_login_stops)
    if not standing:
        return None
    _note_failed(standing)          # on the event loop: it writes the tabs' definitions
    for item in sorted(standing, key=lambda found: found.meta.id in _not_typed):    # stable: newest first within each
        meta = item.meta
        found = await _judge(meta)
        if found is None:
            continue
        moved = await move_to_carry_on(meta)
        if moved is CarryOnMove.NOT_MADE:
            continue
        with claimed(meta.id) as mine:
            if not mine:
                continue
            if moved is CarryOnMove.MOVED:
                due = await _judge_moved(meta, found.stop)
                if due is None:
                    return None         # the move started its claude: one start in a look
            else:
                due = await _judge(meta)        # again: another feature may have typed to it, the usage may have moved
                if due is None:
                    continue
            stage = await _send(meta, due, moved=moved is CarryOnMove.MOVED)
        if stage.counts_as_sent:
            _not_typed.discard(meta.id)
            return meta.id
        if stage is Stage.NOT_TYPED:
            _not_typed.add(meta.id)
            return None         # its claude may have been started: one start in a look
    return None
