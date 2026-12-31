"""The words of the sheet on their way into a tab, after the door has answered: the talk that keeps them is made saying `sending`, the delivery runs
in the background, and the talk then says what came of it: waiting for the answer, not arrived (`failed`), or not known to have arrived (`unsure`).
Words are never sent again by themselves, so that a sentence is not typed twice.

Which talks are on their way is known to this process only. A talk that says `sending` and is on no way of this process was cut off (the backend
stopped, or the book was moved here), so it becomes `unsure` (`settle`): after the start (`settle_declared`, called by `talk_replies.sweep_loop`)
and before the talks of a row are listed.

Used by `doors/talk_sending.py`, `doors/talk_replies.py` and `doors/talk_delivery.py`.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any, Awaitable, Callable, Coroutine

from fastapi import HTTPException

from backend._internal.stop_signal import BackendStopping
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors import deck_wake
from backend.deck.doors.open_books import database_of
from backend.deck.relay import talk_carry
from backend.deck.service import talk_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.talk import KEPT_REASON, TalkState, TalkVia
from backend.routes.agent_messages import UNCONFIRMED_CODE

logger = logging.getLogger(__name__)

#: The reason of words the backend stopped over, and of a delivery that failed with no code of its own.
STOPPED_REASON = "backend_stopped"
UNKNOWN_REASON = "unknown"
#: What an answer of a delivery says when the words are kept and typed later.
_KEPT_MARKS = ("kept", "queued", "held")

#: `(book, talk)` of the talks this process is delivering.
_on_way: set[tuple[str, int]] = set()
#: Held by the threads that put a talk on its way or look for the cut off ones, so that a look cannot see a talk before it is on the way.
_lock = threading.Lock()
_tasks: set[asyncio.Task] = set()


def keep(book: str, database: DeckDatabase, item_id: int, words: str, tab: str, tab_name: str) -> int:
    """Keep the words of the sheet as a talk on its way (the caller then `post`s its delivery). → the talk's number."""
    with _lock:
        talk = talk_service.keep(database, item_id, words, TalkVia.SHEET, tab, tab_name, TalkState.SENDING)
        _on_way.add((book, talk))
    return talk


def keep_again(book: str, database: DeckDatabase, talk: int, tab: str, tab_name: str) -> bool:
    """Put the words of a talk that are not known to be in a tab on their way once more. → False when another call did it first."""
    with _lock:
        is_taken = talk_service.send_again(database, talk, tab, tab_name)
        if is_taken:
            _on_way.add((book, talk))
    return is_taken


def settle(book: str, database: DeckDatabase) -> bool:
    """Say of the talks that were cut off on their way that it is not known whether they arrived. → whether any was."""
    with _lock:
        cut = [talk for talk in talk_service.list_sending(database) if (book, talk.id) not in _on_way]
        for talk in cut:
            talk_service.miss(database, talk.id, TalkState.UNSURE, STOPPED_REASON)
    return bool(cut)


async def settle_declared() -> None:
    """`settle` every book kept here. A book that cannot be opened is logged and does not keep the others from it."""
    for declaration in read_declarations().books:
        try:
            if declaration.database_file.is_file() and await asyncio.to_thread(lambda: settle(declaration.name, database_of(declaration))):
                deck_wake.changed(declaration.name)
        except Exception:  # noqa: BLE001 - the list of a row's talks looks again
            logger.exception("deck talks: the words that were cut off in %s were not looked for", declaration.name)


def _spawn(work: Coroutine[Any, Any, None]) -> None:
    task = asyncio.create_task(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def post(declaration: BookDeclaration, database: DeckDatabase, talk: int, give: Callable[[], Awaitable[dict[str, Any]]]) -> None:
    """Deliver the words of `talk` (`keep`, `keep_again`) by `give` in the background and write what came of it."""
    _spawn(_deliver(declaration.name, database, talk, give))


def may_have_arrived(error: HTTPException) -> bool:
    """Whether the words of a delivery that failed may be in the tab all the same."""
    detail = error.detail if isinstance(error.detail, dict) else {}
    return detail.get("code") == UNCONFIRMED_CODE or bool((detail.get("params") or {}).get("sent"))


def _missed(error: HTTPException) -> tuple[TalkState, str]:
    """→ the state and the reason of a delivery that was refused."""
    code = talk_carry.code_of(error)
    # an error of a machine with no code of its own may come from after the typing
    is_unsure = may_have_arrived(error) or (code is None and error.status_code >= 500)
    return TalkState.UNSURE if is_unsure else TalkState.FAILED, code or UNKNOWN_REASON


async def _deliver(book: str, database: DeckDatabase, talk: int, give: Callable[[], Awaitable[dict[str, Any]]]) -> None:
    try:
        try:
            answer = await give()
        except BackendStopping:
            return      # the talk stays `sending`: the next start says that it is not known whether the words arrived
        except HTTPException as error:
            state, reason = _missed(error)
            logger.warning("deck talks: the words of talk %s of %s did not get through: %s %s", talk, book, state.value, reason)
            await asyncio.to_thread(talk_service.miss, database, talk, state, reason)
        except Exception as error:  # noqa: BLE001 - whatever failed, the talk must not stay on its way; the error may hold the words, so only its kind is logged
            logger.error("deck talks: the delivery of talk %s of %s failed: %s", talk, book, type(error).__name__)
            await asyncio.to_thread(talk_service.miss, database, talk, TalkState.UNSURE, UNKNOWN_REASON)
        else:
            is_kept = any(answer.get(name) for name in _KEPT_MARKS)
            await asyncio.to_thread(talk_service.arrive, database, talk, KEPT_REASON if is_kept else "")
        deck_wake.changed(book)
    finally:
        _on_way.discard((book, talk))


async def settled() -> None:
    """Wait until the deliveries under way are done (work of another event loop, which only a test has, is waited for by looking again)."""
    loop = asyncio.get_running_loop()
    while _tasks:
        own = [task for task in list(_tasks) if task.get_loop() is loop]
        if own:
            await asyncio.gather(*own, return_exceptions=True)
        else:
            await asyncio.sleep(0.01)


def forget_on_way() -> None:
    """Forget which talks are on their way (as a restart of the backend does)."""
    _on_way.clear()
