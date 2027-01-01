"""The account fallback patrol: looks over the tabs on the rollover's interval and at once when one is asked for
(`request_look`: the table of accounts by tier was written, a pin was taken off), a few tabs side by side
(`tab_looks.py`), moves the tabs of an account whose usage is at its line to the account its fallback names (the tabs
whose cache is cold already `ahead_pct` before the line), and brings them back when the usage is over (the tabs whose
cache is cold, once the account is clear of that width; at once when the account they run on has reached its own line
and theirs has not).

What is configured is in `fallback_settings.py`, the judgement in `fallback_judgement.py`, what is read about a tab in
`fallback_sensors.py`; the move itself is `accounts/account_move.py` (see `docs/reference/account-fallback.md`). A
tab asleep is not moved (that would wake it): `move_before_wake` moves it, or brings it back, when it is woken; a tab with
no claude that has a conversation to reopen gets the same move when it is opened again. A tab
whose turn the limit stopped is moved at once, with the tool results of that turn, and told to carry on. A tab whose
account the table of accounts by tier changed (the mark is `moves_at_break`), or that the table keeps on an account it
does not run on, goes there at its next break, warm or not.

A tab that keeps answering is asked once to come to a break (the mark is `pause_asked_at`) when it wants to be
elsewhere whatever its cache is: at once for a line, for the setting at the second look running on the interval that
finds it answering. A look that was asked for moves what can move now and asks no tab anything. When the tab comes to a
break, the same look moves it and tells it to carry on; when it ends its answer and still is at none at two looks
running, it is told to carry on where it is and not asked again for that move.

A tab whose claude could not be read (`claude_unknown`: tmux gave no answer, say) is neither moved nor asked. While
it has a reason to be elsewhere, a look is asked for `UNKNOWN_LOOK_AGAIN_SEC` later, one for all such tabs. So is one
after a move that was refused because the pane could not be read when its claude was to be stopped. That later look
goes over those tabs only.

Moves have places of their own (`MOVES_AT_ONCE`, `tab_looks.py`). A tab that is to move while all are taken waits
holding neither its claim nor a place to read, and is looked at from the start once a place is free.

No line moves a tab onto an account at its hold line, and with both accounts at their lines the tab is not asked to
pause either, and the account hold stops it where it is (`account_hold/`). The setting may send a tab to an account at
a line: such a tab is not asked, and a carry-on it is owed waits for the hold.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from fastapi import HTTPException

from backend._common.config import default_account_id
from backend._common.state import SessionDef, save_sessions_meta, sessions_meta
from backend._common.within import within
from backend.account_fallback.fallback_envelope import (
    LIMIT, PAUSE, carry_on_envelope, pause_envelope, return_pause_envelope, setting_pause_envelope)
from backend.account_fallback.fallback_judgement import (
    Move, Reason, cold_reasons, decide, home_is_limited, home_is_near, is_held_after_its_answer, keeps_move_mark,
    move_reason, pause_overdue, returns_over_target_line, should_ask_to_pause, urgent_move)
from backend.account_fallback.fallback_sensors import TabBreak, read_tab_break, sleeping_stop
from backend.account_fallback.fallback_settings import FallbackRule, display_name_of, read_rules
from backend.account_fallback.tab_looks import TabLooks
from backend.accounts.account_move import is_pane_unread, move_tab_account
from backend.accounts.account_kept import keeps_home
from backend.accounts.client_message import send_to_tab
from backend.accounts.tab_claim import claimed
from backend.accounts.tier_accounts import apply_again_if_a_tab_was_busy
from backend.fork.lineage import LineageCut
from backend.rollover.rollover import TICK_SEC
from backend.sleep.sleep_judgement import CLAUDE_UNKNOWN, TURN_OPEN
from backend.usage.usage import read_all_rate_limits_tail

logger = logging.getLogger(__name__)

# How many tabs are looked at side by side, and how many are moved (= have their claude started again) side by side.
LOOKS_AT_ONCE = 3
MOVES_AT_ONCE = 3
# How long after a look that could not read a tab's claude the next one is asked for.
UNKNOWN_LOOK_AGAIN_SEC = 5.0

# The reasons a tab that is wanted elsewhere was last held for, so that the same reasons are logged once.
_last_blocked: dict[str, tuple[str, ...]] = {}
# The tabs whose request to come to a break has been waited on for too long, so that it is said once.
_gave_up_on: set[str] = set()
# What was last said about a tab that stays on purpose (= it waits for its cache to go cold, or for the account it
# would move to to be under its line), so that the same thing is said once.
_last_note: dict[str, str] = {}
# What the last look saw, for the things that take two looks running: the tabs the setting wants elsewhere that were
# answering, and the tabs that had ended the answer they were asked to end and were at no break.
_seen_answering: set[str] = set()
_seen_held: set[str] = set()
# The account each tab was asked to move to when that request was taken back, so that it is not asked for that move again.
_asked_in_vain: dict[str, str] = {}
# The looks under way.
_looks = TabLooks(LOOKS_AT_ONCE, MOVES_AT_ONCE)
# The loop of the running patrol and the mark that a look is asked for, None while no patrol runs.
_asked: tuple[asyncio.AbstractEventLoop, asyncio.Event] | None = None
# Whether a look over every tab has been asked for, not only over those of `_unread`.
_whole_asked = False
# The look that is to be asked for later, with the loop its timer waits on. None while none waits.
_later: tuple[asyncio.AbstractEventLoop, asyncio.TimerHandle] | None = None
# The tabs the later look goes over: a look of theirs could not read their claude, or their pane when they were to be
# stopped, and none has read them since.
_unread: set[str] = set()


def _accounts_of(session_id: str) -> tuple[str, str] | None:
    """(the account the tab runs on, the account it belongs to), None for a tab that is not in the list."""
    meta = sessions_meta.get(session_id)
    if meta is None:
        return None
    current = meta.account_id or default_account_id() or ""
    return current, meta.fallback_from or current


@dataclass(frozen=True)
class _Lines:
    """What the usage log says about the account a tab belongs to (at its line, within `ahead_pct` of it) and about
    the account it would be moved to, or runs on now (at its own line). None = not known."""
    limited: bool | None = None
    near: bool | None = None
    target_over: bool | None = None


def _is_over_hold_line(rows: list[dict], account: str, now: float) -> bool | None:
    """Whether `account` is at the line where the account hold stops its tabs (False when it has none)."""
    # Imported here: `account_hold` imports this package (its break and its settings), so a module-level import of it
    # would make the two packages import each other.
    from backend.account_hold.hold_judgement import is_over_line  # noqa: PLC0415
    from backend.account_hold.hold_settings import read_rules as read_hold_rules  # noqa: PLC0415
    return is_over_line(rows, read_hold_rules().get(account), now)


def _lines(rows: list[dict], rule: FallbackRule | None, current: str, home: str, now: float) -> _Lines:
    if rule is None:
        return _Lines()
    target = rule.to_account if current == home else current
    return _Lines(limited=home_is_limited(rows, rule, now), near=home_is_near(rows, rule, now),
                  target_over=_is_over_hold_line(rows, target, now))


def _is_at_a_line(rows: list[dict], account: str, now: float) -> bool:
    """Whether `account` is known to be at a line of its own: the fallback's for an account that has one, else the
    hold's."""
    rule = read_rules().get(account)
    at_fallback_line = rule is not None and home_is_limited(rows, rule, now) is True
    return at_fallback_line or _is_over_hold_line(rows, account, now) is True


def _clear_pause(session_id: str, meta: SessionDef) -> None:
    """Forget that the tab was asked to come to a break."""
    _gave_up_on.discard(session_id)
    if meta.pause_asked_at is not None:
        meta.pause_asked_at = None
        save_sessions_meta()


async def _pause(session_id: str, meta: SessionDef, reason: Reason | None, urgent: Move, tab_break: TabBreak,
                 current: str, home: str, rule: FallbackRule | None, rows: list[dict], now: float,
                 answered_before: bool) -> None:
    """A tab that wants to be elsewhere whatever its cache is (`reason`; `urgent` is `urgent_move`) but is not at a
    break: ask it once to come to one when it keeps answering, and say once that the request has gone unanswered for
    too long. For the setting it is asked only when the last look found it answering too (`answered_before`), and not
    when the account it would go to is at a line: it moves there at the end of an answer of its own."""
    if meta.pause_asked_at is not None:
        if session_id not in _gave_up_on and pause_overdue(meta.pause_asked_at, now):
            _gave_up_on.add(session_id)
            logger.info("account fallback: no break after asking to pause session=%s account=%s waited_sec=%d",
                        session_id, current, now - meta.pause_asked_at)
        return
    if reason is None or meta.owes_carry_on:    # one request per tab: one it was sent already brings it to a break
        return
    target = rule.to_account if urgent is Move.MOVE and rule is not None else home
    if _asked_in_vain.get(session_id) == target or not should_ask_to_pause(
            wanted=Move.RETURN if reason is Reason.SETTING else urgent, blocked_by=tab_break.blocked_by,
            stopped_by_limit=tab_break.stop is not None, asked_at=meta.pause_asked_at):
        return
    if reason is Reason.SETTING:
        if not answered_before or _is_at_a_line(rows, target, now):
            return
        request = setting_pause_envelope(current, target, display_name_of(target))
    elif urgent is Move.MOVE:
        request = pause_envelope(current, target, display_name_of(target))
    else:
        request = return_pause_envelope(current, home, display_name_of(current), display_name_of(home))
    meta.pause_asked_at = now
    save_sessions_meta()
    if not (await send_to_tab(session_id, request)).counts_as_sent:
        _clear_pause(session_id, meta)                                   # nothing typed: the next look asks again
        return
    meta.owes_carry_on = True
    save_sessions_meta()
    logger.info("account fallback: asked to pause session=%s account=%s", session_id, current)


async def _take_the_request_back(session_id: str, current: str, target: str) -> None:
    """A tab that ended the answer it was asked to end and is at no break: tell it to carry on where it is, and do not
    ask it again for this move (it moves at its next break). A message it does not take is tried again at the next
    look."""
    meta = sessions_meta.get(session_id)
    if meta is None:
        return
    if meta.owes_carry_on:
        # Imported here: `account_hold` imports this module, so a module-level import of it would be circular.
        from backend.account_hold.hold_resume import continue_tab  # noqa: PLC0415
        if not await continue_tab(session_id, current, stopped=False):
            _seen_held.add(session_id)
            return
    _clear_pause(session_id, meta)
    _asked_in_vain[session_id] = target
    logger.info("account fallback: no break after its answer, told to carry on session=%s account=%s",
                session_id, current)


def _log_move(session_id: str, current: str, target: str, action: Move, lines: _Lines, tab_break: TabBreak,
              cold: tuple[str, ...], returns_over_line: bool, by_setting: bool) -> None:
    """Say what was done to the tab and why: a move because the account is at its line, a move ahead of the line, a
    return because the account the tab ran on reached its own line, a return the setting asked for (`by_setting`), or a
    return (once the cache is cold)."""
    stopped, owed = tab_break.stop is not None, tab_break.owed is not None
    if action is Move.MOVE and lines.limited is True:
        logger.info("account fallback: moved session=%s from=%s to=%s stopped_by_limit=%s continuation_owed=%s",
                    session_id, current, target, stopped, owed)
    elif action is Move.MOVE:
        logger.info("account fallback: moved ahead session=%s from=%s to=%s cold=%s", session_id, current, target,
                    ",".join(cold))
    elif returns_over_line:
        logger.info("account fallback: back because %s is at its line session=%s from=%s to=%s stopped_by_limit=%s "
                    "continuation_owed=%s", current, session_id, current, target, stopped, owed)
    elif by_setting:
        logger.info("account fallback: returned by the setting session=%s from=%s to=%s stopped_by_limit=%s "
                    "continuation_owed=%s", session_id, current, target, stopped, owed)
    else:
        logger.info("account fallback: returned session=%s from=%s to=%s cold=%s stopped_by_limit=%s "
                    "continuation_owed=%s", session_id, current, target, ",".join(cold), stopped, owed)


async def _move(session_id: str, current: str, home: str, rule: FallbackRule | None, action: Move,
                tab_break: TabBreak, lines: _Lines, cold: tuple[str, ...], rows: list[dict], now: float,
                by_setting: bool) -> bool:
    """Do `action` on the tab. True when it moved. A move that fails leaves the tab on the account it was on, and the
    next look tries again. A tab that was stopped by a limit, or still owed the continuation Claude Code booked at a
    limit (the move starts claude again, which loses it), or owed a message to carry on (`owes_carry_on`: it was asked
    to come to a break), is told to carry on; a message that does not reach it stays owed, and so does one for a tab the
    setting (`by_setting`) sent to an account at a line, which the account hold hands over once the tab may run."""
    moving = action is Move.MOVE
    target = rule.to_account if moving and rule is not None else home
    cut = LineageCut.THROUGH_TOOL_RESULTS if tab_break.stop is not None else LineageCut.CLEAN_TURN
    try:
        await move_tab_account(session_id, target, cut=cut, fallback_from=home if moving else None)
    except HTTPException as error:
        logger.warning("account fallback: could not move session=%s from=%s to=%s: %s", session_id, current, target,
                       error.detail)
        if is_pane_unread(error):
            _look_later(session_id)             # the pane answers again in moments, and the tab is still at its break
        return False
    _log_move(session_id, current, target, action, lines, tab_break, cold,
              returns_over_line=returns_over_target_line(current=current, home=home, rule=rule, limited=lines.limited,
                                                         target_over_line=lines.target_over),
              by_setting=by_setting and not moving)
    _last_note.pop(session_id, None)
    _asked_in_vain.pop(session_id, None)
    _seen_answering.discard(session_id)     # also after a look that was asked for: the next move starts to count anew
    _seen_held.discard(session_id)
    meta = sessions_meta.get(session_id)
    if meta is None:
        return True
    _clear_pause(session_id, meta)
    limit = tab_break.stop is not None or tab_break.owed is not None
    if limit or meta.owes_carry_on:
        meta.owes_carry_on = True                # kept until the message is taken: the hold's next look sends it again
        save_sessions_meta()
        if not limit and by_setting and _is_at_a_line(rows, target, now):
            return True
        if (await send_to_tab(session_id, carry_on_envelope(current, target, LIMIT if limit else PAUSE))).counts_as_sent:
            meta.owes_carry_on = False
            save_sessions_meta()
    return True


def _stay_note(session_id: str, current: str, home: str, rule: FallbackRule | None, lines: _Lines,
               cold: tuple[str, ...] | None, pinned: bool) -> str | None:
    """Why a tab stays on purpose, None when it does not: it is on the fallback account and goes back when its cache is
    cold (`cold` = None when the tab was not read), or it would be moved (ahead of the line, or at it) to an account
    that is at its own line."""
    if rule is None or pinned:
        return None
    if current != home and lines.near is False and cold == ():
        return f"returns when cold session={session_id} account={current} home={home}"
    if current == home and lines.limited is False and lines.near is True and lines.target_over is True:
        return (f"not moved ahead of the line because {rule.to_account} is at its line session={session_id} "
                f"account={current}")
    if current == home and lines.limited is True and lines.target_over is True:
        return (f"not moved because {rule.to_account} is at its line too session={session_id} account={current}")
    return None


def _say_stay(session_id: str, note: str | None) -> None:
    """Log the note once, and forget it when the tab no longer stays for that reason."""
    if note is None:
        _last_note.pop(session_id, None)
    elif _last_note.get(session_id) != note:
        _last_note[session_id] = note
        logger.info("account fallback: %s", note)


def _standing_of(session_id: str) -> tuple[tuple[str, str] | None, bool, bool]:
    """What a write of the table of accounts by tier can change about a tab: its accounts, whether the table keeps it on
    the one it belongs to, and its mark to move."""
    meta = sessions_meta.get(session_id)
    if meta is None:
        return None, False, False
    return _accounts_of(session_id), keeps_home(meta), meta.moves_at_break


def _keep_what_the_last_look_saw(session_id: str, answered_before: bool, held_before: bool) -> None:
    """For a look that ends with nothing learned about the tab: put back what it took from the last look on the
    interval."""
    if answered_before:
        _seen_answering.add(session_id)
    if held_before:
        _seen_held.add(session_id)


async def _look(session_id: str, rows: list[dict], now: float, counts: bool = True) -> bool:
    """Look at one tab and move it if it must. True when it moved. Only a look on the interval (`counts`) counts for
    what takes two looks running; one that was asked for moves the tab or leaves everything as it is. A look that has
    to wait for a place to move changes nothing and is run again (`tab_looks.py`)."""
    if _looks.is_run_again(session_id):         # waited for a place: the usage and the time it was given are old by now
        rows, now = await asyncio.to_thread(read_all_rate_limits_tail), time.time()
    was_unread = session_id in _unread
    _unread.discard(session_id)
    answered_before = held_before = False
    if counts:
        answered_before, held_before = session_id in _seen_answering, session_id in _seen_held
        _seen_answering.discard(session_id)
        _seen_held.discard(session_id)
    accounts = _accounts_of(session_id)
    meta = sessions_meta.get(session_id)
    if accounts is None or meta is None or meta.moves_now:    # a switch of whole agents moves it (`switch_mover.py`)
        return False
    current, home = accounts
    rule = read_rules().get(home)
    keep = keeps_home(meta)
    lines = _lines(rows, rule, current, home, now)
    if meta.moves_at_break and not keeps_move_mark(current=current, home=home, near=lines.near,
                                                   pinned=meta.account_pinned, keep=keep):
        meta.moves_at_break = False                     # here, before the early returns: a sleeping tab forgets it too
        save_sessions_meta()
    urgent = urgent_move(current=current, home=home, rule=rule, limited=lines.limited,
                         target_over_line=lines.target_over, pinned=meta.account_pinned, keep=keep)
    reason = move_reason(current=current, home=home, rule=rule, limited=lines.limited, near=lines.near,
                         target_over_line=lines.target_over, pinned=meta.account_pinned, keep=keep,
                         marked=meta.moves_at_break)
    # nothing needs the tab to move now (a usage that is not known says nothing either way)
    if meta.account_pinned or (reason is None and (rule is None or lines.limited is not None)):
        _clear_pause(session_id, meta)
        _asked_in_vain.pop(session_id, None)
    if meta.sleep is not None:
        return False
    from backend.account_hold import new_conversation_account as unstarted  # noqa: PLC0415 (= imports this module)
    standing = _standing_of(session_id)
    if await asyncio.to_thread(unstarted.is_unstarted_tab, session_id):
        # no claude and no conversation: the account is the one its first start would run on, and there is no break
        # to wait for, nothing to carry on and nothing owed
        return await unstarted.settle_account_of_unstarted_tab(session_id)
    wanted = decide(current=current, home=home, rule=rule, limited=lines.limited, at_break=True,
                    pinned=meta.account_pinned, near=lines.near, target_over_line=lines.target_over, keep=keep,
                    marked=meta.moves_at_break)
    if wanted is Move.STAY:
        _last_blocked.pop(session_id, None)
        _say_stay(session_id, _stay_note(session_id, current, home, rule, lines, None, meta.account_pinned or keep))
        return False
    held = False
    with claimed(session_id) as mine:
        # a write of the table since the look above leaves the tab to the next look, which reads it from the start
        if not mine or _standing_of(session_id) != standing:
            if was_unread:
                _look_later(session_id)
            return False
        tab_break = await asyncio.to_thread(read_tab_break, session_id)
        cold = cold_reasons(quiet_minutes=tab_break.quiet_minutes)
        action = decide(current=current, home=home, rule=rule, limited=lines.limited, at_break=tab_break.at_break,
                        pinned=meta.account_pinned, near=lines.near, cold=bool(cold), target_over_line=lines.target_over,
                        keep=keep, marked=meta.moves_at_break)
        if _last_blocked.get(session_id) != tab_break.blocked_by:
            _last_blocked[session_id] = tab_break.blocked_by
            if tab_break.blocked_by:
                logger.info("account fallback: waits session=%s account=%s reasons=%s", session_id, current,
                            ",".join(tab_break.blocked_by))
        if CLAUDE_UNKNOWN in tab_break.blocked_by:
            # nothing was learned about the tab, so what the last look on the interval saw stands
            _keep_what_the_last_look_saw(session_id, answered_before, held_before)
            if reason is not None:
                _look_later(session_id)
            return False
        if action is not Move.STAY:
            if not await _looks.take_move_place(session_id):
                _keep_what_the_last_look_saw(session_id, answered_before, held_before)
                return False
            return await _move(session_id, current, home, rule, action, tab_break, lines, cold, rows, now,
                               by_setting=keep or meta.moves_at_break)
        if not counts:
            return False
        if _looks.leave_move_place(session_id):     # a tab is asked to pause, or told to carry on, from a place to read
            _keep_what_the_last_look_saw(session_id, answered_before, held_before)
            return False
        if is_held_after_its_answer(blocked_by=tab_break.blocked_by, stopped_by_limit=tab_break.stop is not None,
                                    asked_at=meta.pause_asked_at):
            held = True
        else:
            if reason is Reason.SETTING and TURN_OPEN in tab_break.blocked_by:
                _seen_answering.add(session_id)
            await _pause(session_id, meta, reason, urgent, tab_break, current, home, rule, rows, now, answered_before)
        if tab_break.at_break:
            _say_stay(session_id, _stay_note(session_id, current, home, rule, lines, cold, meta.account_pinned or keep))
    if held and held_before:                 # outside the claim: the message to carry on claims the tab itself
        await _take_the_request_back(session_id, current,
                                     rule.to_account if urgent is Move.MOVE and rule is not None else home)
    elif held:
        _seen_held.add(session_id)
    return False


async def tick(counts: bool = True, *, wait: bool = True, unread_only: bool = False) -> list[str]:
    """Look over every tab once, `LOOKS_AT_ONCE` side by side (see `_look` for `counts`), or with `unread_only` over
    the tabs of `_unread` (= the later look). A tab whose look of an earlier round is still under way is left to that
    one, which reads this round's usage rows and time when it has not begun; the later look comes back to it.
    → the tabs that were moved or brought back; with `wait` False the looks are only started, and the answer is
    empty."""
    _unread.intersection_update(sessions_meta)
    if unread_only and not _unread:
        return []
    if not unread_only:                         # a tab the table is put onto here is one this round has to look at
        apply_again_if_a_tab_was_busy()
    if not read_rules() and not any(meta.fallback_from or meta.pause_asked_at is not None
                                    for meta in sessions_meta.values()):
        return []
    rows = await asyncio.to_thread(read_all_rate_limits_tail)
    now = time.time()
    chosen = [session_id for session_id in list(sessions_meta) if not unread_only or session_id in _unread]
    if unread_only and any(_looks.is_running(session_id) for session_id in chosen):
        _arm_later_look()                       # left in `_unread`: the next one looks at it
    started = {session_id: look for session_id in chosen
               if (look := _looks.start(session_id, partial(_look, session_id, rows, now), counts=counts)) is not None}
    if not wait:
        return []
    moved = await asyncio.gather(*started.values())
    return [session_id for session_id, did_move in zip(started, moved) if did_move]


@dataclass(frozen=True)
class WakeDecision:
    """What waking a sleeping tab does to its account: `move` is the judgement (`decide`, at a break, cache cold),
    `current` the account it runs on now, `home` the one it belongs to, `lines` what the usage log says about them."""
    current: str
    home: str
    rule: FallbackRule | None
    lines: _Lines
    move: Move

    @property
    def target(self) -> str:
        """The account the tab runs on once it is awake."""
        if self.move is Move.STAY:
            return self.current
        return self.rule.to_account if self.move is Move.MOVE and self.rule is not None else self.home


def wake_decision(session_id: str, read_rows: Callable[[], list[dict]]) -> WakeDecision | None:
    """Where a tab is woken, by the judgement `move_before_wake` acts on and the lists show. None for a tab that is
    not in the list. `read_rows` reads the usage log, and is called only when the judgement needs it. Blocks on that
    read."""
    accounts = _accounts_of(session_id)
    if accounts is None:
        return None
    current, home = accounts
    rule = read_rules().get(home)
    meta = sessions_meta[session_id]
    keep = keeps_home(meta)
    if (rule is None or keep) and current == home:
        return WakeDecision(current, home, rule, _Lines(), Move.STAY)
    rows = read_rows()
    lines = _lines(rows, rule, current, home, time.time())
    wanted = decide(current=current, home=home, rule=rule, limited=lines.limited, at_break=True,
                    pinned=meta.account_pinned, near=lines.near, target_over_line=lines.target_over, keep=keep)
    return WakeDecision(current, home, rule, lines, wanted)


def accounts_on_wake(read_rows: Callable[[], list[dict]]) -> dict[str, str]:
    """The account each sleeping tab runs on when it is woken, and each tab with no claude and no conversation to reopen runs on
    when it is first started (`account_hold.new_conversation_account`), for the lists (= a tab that is awake is not in
    it). Blocks on reading the usage log, which is read once for all the tabs; call it off the event loop (a tab with
    no claude is told from memory and one record's stat, never from the process table)."""
    from backend.account_hold import new_conversation_account as unstarted  # noqa: PLC0415 (= imports this module)
    rows: list[dict] | None = None

    def read_once() -> list[dict]:
        nonlocal rows
        if rows is None:
            rows = read_rows()
        return rows
    out: dict[str, str] = {}
    for session_id, meta in list(sessions_meta.items()):
        if meta.sleep is None:
            if (unstarted.has_no_conversation_to_resume(session_id)
                    and (target := unstarted.account_to_settle_on(meta, read_once()))):
                out[session_id] = target
            continue
        decision = wake_decision(session_id, read_once)
        if decision is not None:
            out[session_id] = decision.target
    return out


async def move_before_wake(session_id: str, *, carries_on: bool = False) -> bool:
    """Called before a sleeping tab, or a tab with no claude that has a conversation to reopen
    (`new_conversation_account.move_before_reopen`), is reopened: when the account it belongs to is at its line, or near
    it (`ahead_pct`), the tab is moved to the account its fallback names and wakes there; when it runs on the fallback
    account and the account it belongs to is clear of its line, or the account it runs on has reached its own line, it
    is brought back and wakes there. It has no claude, so it is at a break by definition, and its cache is cold. The
    judgement is `wake_decision`, the same one the lists show. `carries_on` says the caller moves the tab to send it a
    message to carry on (`account_move.move_tab_account`): the move then keeps the results of the turn that was cut and
    owes the tab that message. → True when the tab is on the account it is to be reopened on (it stays, or it was
    moved); False when it was to be moved and was not (another move holds it, or the move failed)."""
    decision = await asyncio.to_thread(wake_decision, session_id, read_all_rate_limits_tail)
    if decision is None or decision.move is Move.STAY:
        return True
    current, home, rule, lines = decision.current, decision.home, decision.rule, decision.lines
    moving = decision.move is Move.MOVE
    target = decision.target
    with claimed(session_id) as mine:
        if not mine:
            return False
        asleep = sessions_meta[session_id].sleep is not None
        stop = await asyncio.to_thread(sleeping_stop, session_id)
        # a tab cut off in the middle of its work (`lost_resume/`), or one to be told to carry on, keeps the results of
        # the turn that was cut too
        mid_turn = carries_on or stop is not None or sessions_meta[session_id].lost is not None
        cut = LineageCut.THROUGH_TOOL_RESULTS if mid_turn else LineageCut.CLEAN_TURN
        kind = "asleep=1" if asleep else "no_claude=1"
        try:
            await move_tab_account(session_id, target, cut=cut, fallback_from=home if moving else None,
                                   carries_on=carries_on)
        except HTTPException as error:
            logger.warning("account fallback: a tab with no claude stays on its account session=%s asleep=%d: %s",
                           session_id, asleep, error.detail)
            return False
        _clear_pause(session_id, sessions_meta[session_id])
        _last_note.pop(session_id, None)
        _asked_in_vain.pop(session_id, None)
        if moving:
            logger.info("account fallback: moved%s session=%s from=%s to=%s %s",
                        "" if lines.limited is True else " ahead", session_id, current, target, kind)
        elif returns_over_target_line(current=current, home=home, rule=rule, limited=lines.limited,
                                      target_over_line=lines.target_over):
            logger.info("account fallback: back because %s is at its line session=%s from=%s to=%s %s", current,
                        session_id, current, target, kind)
        else:
            logger.info("account fallback: returned session=%s from=%s to=%s %s", session_id, current, target, kind)
        return True


def request_look() -> None:
    """Have the running patrol look over the tabs now, not at the end of its interval. May be called from any thread;
    nothing happens while no patrol runs."""
    _wake_patrol(whole=True)


def _request_unread_look() -> None:
    """`request_look` for the tabs of `_unread` only."""
    _wake_patrol(whole=False)


def _wake_patrol(*, whole: bool) -> None:
    asked = _asked                       # read once: the patrol may end while another thread is here
    if asked is None:
        return
    loop, mark = asked
    try:
        loop.call_soon_threadsafe(partial(_mark_asked, mark, whole))
    except RuntimeError:
        pass                             # benign: the patrol's loop has closed, there is nothing left to wake


def _mark_asked(mark: asyncio.Event, whole: bool) -> None:
    global _whole_asked
    _whole_asked = _whole_asked or whole
    mark.set()


def _look_later(session_id: str) -> None:
    """Look at the tab again in `UNKNOWN_LOOK_AGAIN_SEC`. Call it on the event loop."""
    _unread.add(session_id)
    _arm_later_look()


def _arm_later_look() -> None:
    """Ask for the later look. One that waits already stands for every tab of `_unread`."""
    global _later
    loop = asyncio.get_running_loop()
    if _later is None or _later[0] is not loop:
        _later = (loop, loop.call_later(UNKNOWN_LOOK_AGAIN_SEC, _ask_for_the_later_look))


def _ask_for_the_later_look() -> None:
    global _later
    _later = None
    _request_unread_look()


def _drop_the_later_look() -> None:
    global _later
    if _later is not None:
        _later[1].cancel()
        _later = None


async def fallback_loop(interval_sec: float = TICK_SEC) -> None:
    """Look over the tabs every `interval_sec` (= the rollover's interval), and at once when `request_look` asks. A look
    asked for does not put off the next one on the interval. No round waits for the looks at the tabs to end."""
    global _asked, _whole_asked
    logger.info("fallback_loop started (interval=%ds)", interval_sec)
    loop, asked = asyncio.get_running_loop(), asyncio.Event()
    _asked = (loop, asked)
    due = loop.time() + interval_sec
    try:
        while True:
            try:
                await within(asked.wait(), max(0.0, due - loop.time()))
            except TimeoutError:
                pass                                        # benign: the interval passed with no look asked for
            counts = loop.time() >= due or not asked.is_set()
            whole = counts or _whole_asked
            _whole_asked = False
            asked.clear()                                   # before the look: what is written during it asks again
            try:
                await tick(counts, wait=False, unread_only=not whole)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("fallback_loop iteration failed")
            if counts:
                due = loop.time() + interval_sec
    except asyncio.CancelledError:
        logger.info("fallback_loop cancelled")
        await _looks.cancel()
        raise
    finally:
        _asked, _whole_asked = None, False
        _unread.clear()
        _drop_the_later_look()
