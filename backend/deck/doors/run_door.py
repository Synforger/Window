"""The mouth of the run: the doors that start and stop it (rows of the books kept here, and of a book kept on the other machine, whose own door is
called with its rows), the notices a press, a stop and the patrol owe to tabs (one for each holding tier and machine, `doors/notice_sender.py` sends them; the patrol also takes off
the waits that have ended and finds the held rows),
the `run` and `in_hand` fields of the rows the screen reads, whether a tab is at work and why one cannot take a word, and the look of the ten-minute
patrol (`check_loop.py`). Used by `routes/deck_operator.py`, `routes/deck.py` (a tab's
add to the run, which tells through `tell_put_in`, and a tab's close of a row, through `tell_closed`) and `check_loop.py`.
"""
from __future__ import annotations

import asyncio
import functools
import logging
from typing import Any, Callable, Sequence

from fastapi import HTTPException

from backend._common import config as _config
from backend._common.state import sessions_meta
from backend.deck.book_declaration import BookDeclaration, RemoteBook
from backend.deck.doors import book_reader, deck_wake, notice_sender, until_door
from backend.deck.doors.open_books import database_of
from backend.deck.notice import Notice
from backend.deck.relay.relay_call import BOOK, RelayCall
from backend.deck.relay.relay_send import carry
from backend.deck.rules import run_state
from backend.deck.rules.notices import is_release
from backend.deck.service import press_service, read_service, run_service, wait_release_service
from backend.deck.service.change_result import ChangeResult
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import NoticeKind, State
from backend.deck.writer import Writer
from backend.permission_window import window_state
from backend.routes.overview import is_busy
from backend.tab_stop.stop_kinds import HOLD_LINE
from backend.tab_stop.stop_reason import stop_of
from backend.tab_work.work_judgement import WorkState
from backend.tab_work.work_sensors import read_work

logger = logging.getLogger(__name__)

RUN_PATH = "/deck/operator/run"
STOP_PATH = "/deck/operator/run/stop"
#: The refusals of a carried call that mean the book is not there to be written for now.
_UNREACHABLE_CODES = ("deck_book_unreachable", "deck_peer_version_old")

Row = tuple[str, int]

#: Why a tab that waits at a permission window cannot take a word, beside the kinds of stop the client names (`tab_stop/stop_kinds.py`).
PERMISSION_WINDOW = "permission"


def _with_children(tab_id: str) -> list[str]:
    return [tab_id, *(child_id for child_id, tab in list(sessions_meta.items()) if tab.child and tab.parent_id == tab_id)]


def is_at_work(tab_id: str) -> bool:
    """Whether the claude of the tab, or of a child tab of it, is answering now. A tab this machine does not have is not."""
    return any(is_busy(one) for one in _with_children(tab_id))


def read_tab_work(tab_id: str) -> run_state.TabWork:
    """One tab as `tab_work/` reads it (its processes and its conversation record with it); a tab of another machine is unknown. Blocking."""
    reading = read_work(tab_id, int(run_state.NUDGE_AFTER.total_seconds() // 60))
    return run_state.TabWork(working=reading.state is WorkState.WORKING, recent=reading.recent, unknown=reading.state is WorkState.UNKNOWN)


def stop_of_tab(tab_id: str) -> str | None:
    """Why the tab cannot take a word now: it waits at a permission window, the account hold keeps it, or it stopped on a limit, a lapsed login or another
    error no message gets past (`tab_stop/stop_reason.py`). None for a tab that can, one that is answering and one this machine does not have. Blocking."""
    meta = sessions_meta.get(tab_id)
    if meta is None:
        return None
    if window_state.is_open(tab_id):
        return PERMISSION_WINDOW
    if is_busy(tab_id):
        return None
    # asked of a sleeping tab only: for one that is awake the hold looks at the process table, and `stop_of` names its stop
    if meta.sleep is not None and notice_sender.held_now(tab_id):
        return HOLD_LINE
    stop = stop_of(meta)
    return stop.kind if stop is not None else None


def seats() -> run_service.Seats:
    """What one look knows of the tabs besides what they do; each tab's stop is read once."""
    read = functools.cache(read_tab_work)

    def children_of(tab_id: str) -> list[run_state.ChildWork]:
        return [run_state.ChildWork(tuple(tab.deck_rows), tab.created_at, read(child_id).working)
                for child_id, tab in list(sessions_meta.items()) if tab.child and tab.parent_id == tab_id]

    return run_service.Seats(notice_sender.tab_for, functools.cache(stop_of_tab), children_of)


def patrol_look() -> run_service.TabLook:
    """The look of one patrol at what a tab and its child tabs do; each tab is read once."""
    read = functools.cache(read_tab_work)

    def look(tab_id: str) -> run_state.TabWork:
        return run_state.together(read(one) for one in _with_children(tab_id))

    return look


def with_runs(database: DeckDatabase, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`rows` of one book, each given its `run` field (null for a row not in the run) and `in_hand`: whether a press would add nothing, the row
    being in the run and not stuck, or being worked on and moving. Put in each time, since the tabs at work are no part of the book."""
    started = [row["id"] for row in rows if row.get("run_at") or row.get("state") == State.DOING.value]
    fields = run_service.screen_fields(database, started, is_at_work, seats())
    return [{**row, **fields.get(row["id"], {"run": None, "in_hand": False})} for row in rows]


def _rows_as_they_stand(database: DeckDatabase, book: str, item_ids: Sequence[int]) -> list[dict[str, Any]]:
    """The rows `item_ids` as the list of the screen reads them, so that the screen puts them in place without reading the list."""
    return with_runs(database, book_reader.kept_rows(database, book, item_ids))


async def start(writer: Writer, rows: Sequence[Row], *, carried_book: str | None) -> dict[str, Any]:
    """`POST /deck/operator/run`: → `{ok, started, refused, items}`. `items` are the started rows of the books kept here as they now
    stand. `carried_book` is the one book a call carried here by the other machine was judged for (None for a call of this machine's
    screen): a carried call writes into that book only, and is answered with no rows, since the machine that carried it reads none."""
    local, remote, unknown = _by_book(rows, carried_book)
    started: list[dict[str, Any]] = []
    refused = [{"book": book, "item": item, "code": "not_found"} for book, item in unknown]
    items: list[dict[str, Any]] = []
    for declaration, item_ids in local:
        database = await asyncio.to_thread(database_of, declaration)
        pressed = await asyncio.to_thread(press_service.press, database, writer, item_ids, is_at_work)
        started += [{"book": declaration.name, "item": item_id} for item_id in pressed.started]
        refused += [{"book": declaration.name, "item": item_id, "code": code} for item_id, code in pressed.refused]
        await tell_put_in(declaration.name, database, pressed)
        if pressed.started:
            with deck_wake.changed_around(declaration.name):
                if carried_book is None:
                    items += await asyncio.to_thread(_rows_as_they_stand, database, declaration.name, pressed.started)
    for book, item_ids in remote:
        answer = await _carried(RUN_PATH, book, item_ids)
        if answer is None:
            refused += [{"book": book.name, "item": item_id, "code": "book_unreachable"} for item_id in item_ids]
            continue
        started += answer.get("started", [])
        refused += answer.get("refused", [])
    return {"ok": True, "started": started, "refused": refused, "items": items}


def tell_closed(book: str, database: DeckDatabase, result: ChangeResult, *, tier: str | None, is_the_writers: Callable[[Notice], bool]) -> dict[str, Any]:
    """Tell what a tab's close of a row owes, and say in the answer of the close which rows come next. → `{told, started_next, candidates}`. A row of the
    writer's own tier that the answer names is not told to it a second time. A row of the writer's that the close freed and did not start is named as what
    it may go on with, wherever it sits, for no notice tells the writer of it; when nothing starts, the rows of its tier left beside the closed one are too."""
    claimed = run_service.claim_starts(database, result.notices)
    started = [notice for notice in claimed if run_state.has_start_mark(notice)]
    said = {notice.item_id for notice in started if notice.to == tier}
    # a wait Deck took off is news to the tab that closed the row too, unless the answer names the row as started
    owed = [notice for notice in claimed if notice.item_id not in said and (is_release(notice) or not is_the_writers(notice))]
    told = notice_sender.tell_claimed(book, database, owed)
    rows = [(notice, read_service.get_item(database, notice.item_id)) for notice in started]
    kept_back = [notice.item_id for notice in claimed if notice.kind is NoticeKind.UNBLOCKED and notice not in started and notice not in owed]
    freed = [row for number in kept_back if (row := read_service.get_item(database, number)) is not None and row.state is State.TODO]
    beside = [] if started or tier is None else run_service.left_beside(database, result.item.id or 0, tier)
    return {"told": told,
            "started_next": [{"id": row.id, "title": row.title, "mine": notice.to == tier} for notice, row in rows if row is not None],
            "candidates": [{"id": row.id, "title": row.title} for row in (*freed, *(row for row in beside if row.id not in kept_back))]}


async def tell_put_in(book: str, database: DeckDatabase, put_in: run_service.PutIn) -> None:
    """Send what rows put into the run owe: what bringing them in decided, the stops written again without them, and the start of the ones to be told now."""
    notice_sender.tell(book, database, (*put_in.notices, *put_in.replacements))
    await _tell(book, database, NoticeKind.RUN_START, put_in.calls)


async def stop(writer: Writer, rows: Sequence[Row], *, carried_book: str | None) -> dict[str, Any]:
    """`POST /deck/operator/run/stop`: → `{ok, stopped, items}`, `items` as `start` gives them. A row of a book that cannot be reached
    is not stopped and is not named."""
    local, remote, _ = _by_book(rows, carried_book)
    stopped: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    for declaration, item_ids in local:
        database = await asyncio.to_thread(database_of, declaration)
        found = await asyncio.to_thread(run_service.stop, database, writer, item_ids)
        stopped += [{"book": declaration.name, "item": item_id} for item_id in found.stopped]
        await _tell_stop(declaration.name, database, found)
        if found.stopped:
            with deck_wake.changed_around(declaration.name):
                if carried_book is None:
                    items += await asyncio.to_thread(_rows_as_they_stand, database, declaration.name, found.stopped)
    for book, item_ids in remote:
        if (answer := await _carried(STOP_PATH, book, item_ids)) is not None:
            stopped += answer.get("stopped", [])
    return {"ok": True, "stopped": stopped, "items": items}


async def look_in_books() -> int:
    """One look of the patrol at every book kept here: the rows whose time has come start, the waits that have ended are taken off their rows, then the rows of the run are looked at. → how
    many rows it freed, told, told again or marked stuck, and how many words of held rows it owes."""
    total = 0
    look = patrol_look()
    for declaration in read_declarations().books:
        if not declaration.database_file.is_file():
            continue
        try:
            database = await asyncio.to_thread(database_of, declaration)
            reached = await asyncio.to_thread(run_service.start_reached, database, functools.partial(until_door.window_moved_on, database))
            await _tell(declaration.name, database, NoticeKind.RUN_START, reached)
            freed = await asyncio.to_thread(wait_release_service.release, database)
            # told before the run is looked at, so that a row freed into the run is written as told and is not told twice
            notice_sender.tell(declaration.name, database, freed.notices)
            found = await asyncio.to_thread(run_service.patrol, database, look, seats())
            await _tell(declaration.name, database, NoticeKind.RUN_START, found.to_start)
            await _tell(declaration.name, database, NoticeKind.RUN_NUDGE, found.to_nudge)
            notice_sender.tell(declaration.name, database, found.blocked)
            if found.unknown:
                logger.info("deck run rows of another machine's tabs, told nothing book=%s count=%d", declaration.name, len(found.unknown))
        except Exception:  # noqa: BLE001 (one book that cannot be looked at does not keep the others from it)
            logger.exception("deck run look failed book=%s", declaration.name)
            continue
        if done := len(reached) + len(freed.rows) + len(found.to_start) + len(found.to_nudge) + len(found.stuck) + len(found.blocked):
            total += done
            deck_wake.changed(declaration.name)
    return total


def _by_book(rows: Sequence[Row], carried_book: str | None) -> tuple[list[tuple[BookDeclaration, list[int]]], list[tuple[RemoteBook, list[int]]], list[Row]]:
    """`rows` as the books kept here, the books kept on the other machine, and the rows of no book this call may write."""
    declared = read_declarations()
    named: dict[str, list[int]] = {}
    for book, item_id in rows:
        named.setdefault(book, []).append(item_id)
    local: list[tuple[BookDeclaration, list[int]]] = []
    remote: list[tuple[RemoteBook, list[int]]] = []
    unknown: list[Row] = []
    for book, item_ids in named.items():
        allowed = carried_book is None or book == carried_book
        if allowed and (here := declared.find(book)) is not None:
            local.append((here, item_ids))
        elif carried_book is None and (there := declared.find_remote(book)) is not None:
            remote.append((there, item_ids))
        else:
            unknown += [(book, item_id) for item_id in item_ids]
    return local, remote, unknown


async def _carried(path: str, book: RemoteBook, item_ids: Sequence[int]) -> dict[str, Any] | None:
    """What the door `path` of the machine that keeps `book` answers for these rows; None when it cannot be reached."""
    call = RelayCall(book.name, "POST", path, {BOOK: book.name}, {"rows": [{"book": book.name, "item": item_id} for item_id in item_ids]})
    try:
        answer = await carry(book, call, {"tab": None, "tier": None, "machine": _config.MACHINE_NAME}, None)
    except HTTPException as error:
        if isinstance(error.detail, dict) and error.detail.get("code") in _UNREACHABLE_CODES:
            logger.info("deck run not carried, book=%s: %s", book.name, error.detail.get("code"))
            return None
        raise
    if answer.status != 200 or not isinstance(answer.body, dict):
        raise HTTPException(answer.status, answer.body.get("detail") if isinstance(answer.body, dict) else "")
    return answer.body


async def _by_holder(database: DeckDatabase, calls: Sequence[run_service.Call]) -> dict[tuple[str, str | None], list[int]]:
    """The rows of `calls` by the tier that holds them and the machine its notice goes to, each list in the order given."""
    groups: dict[tuple[str, str | None], list[int]] = {}
    for call in calls:
        route = await notice_sender.run_route(database, call.tier, call.item_id)
        groups.setdefault((call.tier, route.machine), []).append(call.item_id)
    return groups


async def _tell(book: str, database: DeckDatabase, kind: NoticeKind, calls: Sequence[run_service.Call]) -> None:
    groups = await _by_holder(database, calls)
    notice_sender.tell(book, database, [Notice(kind, tier, item_ids[0], run_state.numbers_detail(item_ids)) for (tier, _), item_ids in groups.items()])


async def _tell_stop(book: str, database: DeckDatabase, found: run_service.Stopped) -> None:
    working = await _by_holder(database, found.working)
    queued = await _by_holder(database, found.queued)
    notices = [Notice(NoticeKind.RUN_STOP, holder[0], (working.get(holder) or queued[holder])[0], run_state.stop_detail(working.get(holder, []), queued.get(holder, [])))
               for holder in dict.fromkeys([*working, *queued])]
    notice_sender.tell(book, database, [*notices, *found.replacements])
