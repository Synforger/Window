"""Takes the answer of a tab for a talk, on the machine of the tab, and hands it to the machine that keeps the book.

The `Stop` hook gives the last answer of the turn that ended (`turn_ended`): it is taken for the talks whose words that turn read
(`doors/talk_turn.py`). The record is read inside the hook's own call, before the tab's claude can start its next turn; judging and writing are
left to a task. A turn can end with no `Stop` (an Escape, a restart of the backend), so a patrol looks too (`sweep`): a turn that was broken off or
followed by another one, a tab that was closed or changed its conversation, and a wait older than `WAIT_KEPT_SEC` end the talk as answered in the
tab's conversation. A record is read off the event loop, except inside the hook. An answer the keeper does not take stays and is handed over at a
later look, until the keeper says the talk is gone or the wait is too old. Words kept after they were typed (the chat's) may find their turn over already: its answer is read from the record (`look_back`).

An answer is the tab's own words, so the guard judges it for the place of the book before it is copied; with no command to judge by, a refusal or a
check that could not run, it is dropped and the talk is answered in the tab's conversation. The answer is in no log and, until it has passed, in no
file.

Words that are not known to have arrived (`talk_outbox.py`) are ended only by an answer or by a turn that read them.

Used by `routes/hooks.py`, `doors/talk_delivery.py`, `doors/talk_sending.py` and `deck/loops.py`.
"""
from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any, Coroutine

from fastapi import HTTPException

from backend._common.prose_language import foreign_prose
from backend._common.state import session_language, sessions_meta
from backend._internal.stop_signal import BackendStopping
from backend.deck.doors import deck_wake, talk_outbox, talk_record
from backend.deck.doors.guard_commands import write_command
from backend.deck.doors.open_books import database_of
from backend.deck.doors.talk_turn import TurnRead, read_turn
from backend.deck.doors.write_check import check_write
from backend.deck.relay import talk_carry
from backend.deck.service import talk_service
from backend.deck.store import talk_waits
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.talk_waits import TalkWait
from backend.deck.talk import TalkState, TalkVia

logger = logging.getLogger(__name__)

SWEEP_INTERVAL_SEC = 30.0
#: How long an answer is waited for, or handed to a keeper that does not take it, before the talk is left to the tab's conversation.
WAIT_KEPT_SEC = 7 * 24 * 3600.0
#: What a keeper answers (404) when it has no such talk or row, so that there is nobody to hand the answer to.
GONE_CODES = ("deck_not_found", "deck_row_gone", "deck_unknown_book")

_tasks: set[asyncio.Task] = set()
#: The waits whose answer is being judged or handed over by this process. A wait that says it was claimed and is not here was cut off by a restart.
_in_flight: set[str] = set()
#: The record of each wait as the last look read it (`talk_record.stamp_of`).
_seen: dict[str, tuple[str, int, int]] = {}


def forget_in_flight() -> None:
    """Forget what was under way and what was seen (as a restart of the backend does)."""
    _in_flight.clear()
    _seen.clear()


async def settled() -> None:
    """Wait until what `turn_ended` and `look_back` left to the background is done (work of another event loop, which only a test has, is waited
    for by looking again)."""
    loop = asyncio.get_running_loop()
    while _tasks:
        own = [task for task in list(_tasks) if task.get_loop() is loop]
        if own:
            await asyncio.gather(*own, return_exceptions=True)
        else:
            await asyncio.sleep(0.01)


def _spawn(work: Coroutine[Any, Any, None]) -> None:
    task = asyncio.create_task(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def _turn_of(wait: TalkWait) -> TurnRead | None:
    used = talk_waits.used_rows() if wait.via == TalkVia.CHAT else frozenset()
    return read_turn(talk_record.rows_since(wait.tab, wait.since), needle=wait.needle, via=wait.via, since=wait.since, used=used)


def forget_waits(book: str, item: int, talk: int) -> None:
    """Stop waiting on this machine for the answers to an earlier sending of a talk that is sent again."""
    for wait in talk_waits.all_waits():
        if (wait.book, wait.item, wait.talk) == (book, item, talk):
            talk_waits.remove(wait.key)


def _claim(wait: TalkWait) -> None:
    wait.claimed = True
    talk_waits.keep(wait)
    _in_flight.add(wait.key)


def turn_ended(tab_id: str, reply: str) -> None:
    """The `Stop` hook of a turn of `tab_id` whose last answer is `reply`. Returns at once and raises nothing: a hook is not held by a talk."""
    try:
        for wait in talk_waits.of_tab(tab_id):
            if wait.claimed or wait.state is not None:
                continue
            turn = _turn_of(wait)
            if turn is None:
                continue
            talk_waits.use_row(turn.row_id)
            _claim(wait)
            _spawn(_judge_and_hand(wait, None if turn.is_broken or turn.is_followed else reply, is_read=True))
    except Exception as error:  # noqa: BLE001 - the hook answers whatever happens here; the answer itself is never written to the log
        logger.error("deck talks: the end of a turn was not read: tab=%s %s", tab_id, type(error).__name__)


def _still_waited_for(key: str) -> TalkWait | None:
    """The wait `key` when its answer is still to be taken: not claimed by this process or handed over since it was last read."""
    wait = talk_waits.read(key)
    return wait if wait is not None and key not in _in_flight and not wait.claimed and wait.state is None else None


async def look_back(wait: TalkWait) -> None:
    """Words that were kept after they were typed: when their turn is over already, its answer is taken from the record now."""
    turn = await asyncio.to_thread(_turn_of, wait)
    if turn is None or not (turn.is_broken or turn.is_ended):
        return
    reply: str | None = None if turn.is_broken else turn.reply
    if reply and foreign_prose(reply, session_language(wait.tab)):
        if not turn.is_followed:
            return      # the answer is said again in the language of the tab; its `Stop` brings that one
        reply = None
    # the `Stop` of the turn may have taken the wait, or its row for another talk, while the record was read
    if (found := _still_waited_for(wait.key)) is None or turn.row_id in talk_waits.used_rows():
        return
    talk_waits.use_row(turn.row_id)
    _claim(found)
    _spawn(_judge_and_hand(found, reply, is_read=True))


async def judged(place: Path, reply: str) -> bool:
    """Whether the guard lets `reply` be written into the place of a book. With no command to judge by, it does not."""
    try:
        if write_command() is None:
            return False
        await check_write(place, reply)
    except BackendStopping:
        raise
    except HTTPException as error:
        code = error.detail.get("code") if isinstance(error.detail, dict) else error.status_code
        logger.info("deck talks: an answer is not copied into the book (%s)", code)
        return False
    except Exception as error:  # noqa: BLE001 - a check that did not run lets nothing through; its error may hold the answer, so only its kind is logged
        logger.warning("deck talks: an answer could not be judged: %s", type(error).__name__)
        return False
    return True


def _place_of(wait: TalkWait) -> Path | None:
    declared = read_declarations()
    book = declared.find(wait.book) if wait.keeper is None else declared.find_remote(wait.book)
    return book.place if book is not None else None


async def _judge_and_hand(wait: TalkWait, reply: str | None, *, is_read: bool) -> None:
    """Take `reply` as the outcome of a wait and hand it over; `is_read`: the record shows that a turn read the words."""
    try:
        place = _place_of(wait)
        passed = bool(reply and reply.strip()) and place is not None and await judged(place, reply or "")
        wait.state = TalkState.ANSWERED.value if passed else TalkState.ELSEWHERE.value
        wait.reply = reply if passed else None
        talk_waits.keep(wait)
        await _hand(wait, is_read=is_read)
    finally:
        _in_flight.discard(wait.key)


async def _hand(wait: TalkWait, *, is_read: bool = False) -> None:
    """Write the outcome of a wait into the book, here or on the machine that keeps it. A keeper that does not answer leaves the wait for the next look."""
    declared = read_declarations()
    if wait.keeper is None:
        if (declaration := declared.find(wait.book)) is not None:
            database = await asyncio.to_thread(database_of, declaration)
            if await asyncio.to_thread(talk_service.finish, database, wait.talk, TalkState(wait.state), wait.reply, is_arrival_known=is_read):
                deck_wake.changed(declaration.name)
    elif (remote := declared.find_remote(wait.book)) is not None and remote.machine == wait.keeper:
        try:
            await talk_carry.reply(remote, wait.item, wait.talk, TalkState(wait.state), wait.reply)
        except (talk_carry.Unreachable, HTTPException) as error:
            is_gone = isinstance(error, HTTPException) and error.status_code == 404 and talk_carry.code_of(error) in GONE_CODES
            if not is_gone and time.time() - wait.since <= WAIT_KEPT_SEC:
                return      # the next look hands it over again
            logger.warning("deck talks: the answer of talk %s of %s is given up: %s does not take it", wait.talk, wait.book, wait.keeper)
    talk_waits.remove(wait.key)


def _is_over(wait: TalkWait, turn: TurnRead | None) -> bool:
    """Whether no answer can come any more, by what the record says of the turn (None: the words have not entered it)."""
    if turn is not None:
        return turn.is_broken or turn.is_followed
    if wait.conversation is None:
        return False
    current = talk_record.conversation_of(wait.tab)
    return current is not None and current != wait.conversation


async def _look_at(key: str, now: float) -> None:
    if key in _in_flight or (wait := talk_waits.read(key)) is None:
        return
    if wait.state is not None:
        await _hand(wait)
        return
    is_read = False
    if not (wait.claimed or wait.tab not in sessions_meta or now - wait.since > WAIT_KEPT_SEC):
        stamp = talk_record.stamp_of(wait.tab)
        if stamp is not None and _seen.get(key) == stamp:
            return
        turn = await asyncio.to_thread(_turn_of, wait)
        # the `Stop` of the turn may have taken the wait while the record was read
        if (found := _still_waited_for(key)) is None:
            return
        wait = found
        if not _is_over(wait, turn):
            if stamp is not None:
                _seen[key] = stamp
            return
        is_read = turn is not None
    _claim(wait)
    await _judge_and_hand(wait, None, is_read=is_read)


async def sweep(*, book: str | None = None, item: int | None = None) -> None:
    """One look at the waits of this machine (of one row with `book` and `item`): what is owed to a keeper is handed over, and a talk that can get
    no answer any more is ended. A record that has not been written since the last look is not read again."""
    now = time.time()
    waits = talk_waits.all_waits()
    for key in _seen.keys() - {wait.key for wait in waits}:
        del _seen[key]
    for wait in waits:
        if book is not None and (wait.book, wait.item) != (book, item):
            continue
        try:
            await _look_at(wait.key, now)
        except BackendStopping:
            raise
        except Exception as error:  # noqa: BLE001 - one wait that fails does not keep the others, or a list of talks, from being looked at
            logger.error("deck talks: a look at talk %s of %s failed: %s", wait.talk, wait.book, type(error).__name__)


async def sweep_loop(interval_sec: float = SWEEP_INTERVAL_SEC) -> None:
    try:
        await talk_outbox.settle_declared()      # words a stop of the backend cut off on their way
    except Exception as error:  # noqa: BLE001 - the list of a row's talks looks again
        logger.error("deck talks: the look for words cut off on their way failed: %s", type(error).__name__)
    while True:
        await asyncio.sleep(interval_sec)
        try:
            await sweep()
        except Exception as error:  # noqa: BLE001 - the next look tries again
            logger.error("deck talks: a look over the waits failed: %s", type(error).__name__)
