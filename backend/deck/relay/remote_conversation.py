"""The conversation a row or a proposal of a book kept on the other machine is talked about in, found from this machine: the screen is on this machine.

The doors that go to a tab (`routes/deck_operator.py`: "to the conversation" of a row and of a proposal) are not carried to the machine that keeps the
book. They read the row (or the proposal) there, through the doors of the screen that read (`relay_send.py`). A tab of this machine that the row names (a tab that asked from here is
written `<this machine's name>:<its id>` in a book of the other machine, `relayed_caller.py`) is opened here; a tab of another machine is answered as the page of its
conversation there, once that machine says it is there; else the tab of a tier is found and placed here, chosen as for a book of this machine
(`doors/row_conversation.py`). A proposal keeps to
this machine: its tab when it is here, else the tab of its tier. Nothing is taken over (nothing is written in the book). The words written in the sheet of a row are
carried to the keeper (`doors/talk_sending.py`), which is told them, so they are judged here first. Used by `routes/deck_operator.py`.
"""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from backend._common import config as _config
from backend._common.errors import raise_error
from backend._common.state import sessions_meta
from backend.deck.book_declaration import BookDeclaration, RemoteBook
from backend.deck.doors import peer_books, tab_opener, talk_delivery
from backend.deck.doors.row_conversation import tier_tab_for_talk
from backend.deck.doors.tab_alive import tab_is_alive
from backend.deck.doors.tier_holder import holder_tab
from backend.deck.doors.tier_id import split_tier_id
from backend.deck.doors.write_check import check_write
from backend.deck.relay import talk_carry
from backend.deck.relay.relay_call import BOOK, RelayCall
from backend.deck.relay.relay_send import carry
from backend.deck.relay.relayed_caller import TAB_SEPARATOR
from backend.deck.rules.talk_party import machine_and_tab

ITEMS_PATH = "/deck/operator/items"
YOUR_TURN_PATH = "/deck/operator/your-turn"


def _stand_in(remote: RemoteBook) -> BookDeclaration:
    """The declaration of the book as the doors that place a tab read it: its name and its place on this machine, no boundary."""
    return BookDeclaration(remote.name, remote.place, remote.place, None)


async def _read(remote: RemoteBook, path: str) -> dict[str, Any]:
    """What the machine that keeps the book answers a read of the screen for this book. Raises the refusal it gave (`deck_book_unreachable` when it does not answer)."""
    call = RelayCall(remote.name, "GET", path, {BOOK: remote.name}, None)
    answer = await carry(remote, call, {"tab": None, "tier": None, "machine": _config.MACHINE_NAME}, None)
    if answer.status != 200 or not isinstance(answer.body, dict):
        raise HTTPException(answer.status, answer.body.get("detail") if isinstance(answer.body, dict) else "")
    return answer.body


async def _rows(remote: RemoteBook) -> dict[int, dict[str, Any]]:
    body = await _read(remote, ITEMS_PATH)
    return {row["id"]: row for found in body.get("books", []) if found.get("name") == remote.name for row in found.get("items", []) if isinstance(row.get("id"), int)}


def _tab_of_this_machine(name: object) -> str | None:
    """The tab of this machine a book of the other machine names with `name` (`<this machine's name>:<id>`), when it is still there."""
    prefix = f"{_config.MACHINE_NAME}{TAB_SEPARATOR}"
    if isinstance(name, str) and name.startswith(prefix) and name.removeprefix(prefix) in sessions_meta:
        return name.removeprefix(prefix)
    return None


def _tiers_holding(row: dict[str, Any], rows: dict[int, dict[str, Any]]) -> list[str]:
    """The tiers that hold the row, the one that holds the task it is under first (the task itself, for a task that asks): as `row_places.tiers_holding`."""
    task = row if row.get("level") == "task" else rows.get(row.get("parent_id")) if row.get("parent_id") is not None else None
    named = [task.get("assignee"), task.get("owner")] if task is not None else []
    return [tier_id for tier_id in dict.fromkeys([*named, row.get("owner")]) if isinstance(tier_id, str) and split_tier_id(tier_id) is not None]


def _page(machine: str, remote: RemoteBook, item_id: int, title: object) -> dict[str, Any]:
    return {"ok": True, "machine": machine, "url": peer_books.talk_url(machine, remote.name, item_id, title if isinstance(title, str) else None)}


async def open_row_conversation(remote: RemoteBook, item_id: int) -> dict[str, Any]:
    """Open the conversation of the row `item_id` of the book `remote`. → `tab_opener.open_tab`'s answer for a tab of this machine (the row is not
    taken over), `{ok, machine, url}` for a tab of another machine that is there."""
    rows = await _rows(remote)
    row = rows.get(item_id)
    if row is None:
        raise_error(404, "deck_row_gone", "その行はもうありません", item=item_id)
    if isinstance(written := row.get("counterpart_tab"), str) and written:
        here = _config.MACHINE_NAME
        machine, tab = machine_and_tab(written, keeper=remote.machine, machines=[here, *_config.AGENT_MESSAGE_PEERS])
        if machine != here:
            if await talk_carry.has_tab(RemoteBook(remote.name, machine, remote.place), item_id, tab):
                return _page(machine, remote, item_id, row.get("title"))
        elif tab in sessions_meta:
            return {**await tab_opener.open_tab(tab), "taken_over": False}
    tab = await tier_tab_for_talk(_stand_in(remote), level=row["level"], owner=row.get("owner"), holding=_tiers_holding(row, rows), item=item_id)
    return {**await tab_opener.open_tab(tab), "taken_over": False}


async def send_words_that_stay(remote: RemoteBook, item_id: int, text: str) -> dict[str, Any] | None:
    """Judge the words of the sheet before they go to the machine that keeps `remote`, which is told them whichever tab gets them. → None when they may
    go (blank words go too: the keeper refuses them). When the guard refuses them they still reach a tab of this machine, with no talk kept in the book
    of the other one: → `{ok, tab, kept, talk: None, tab_name}`. A row whose tab is on another machine gets the guard's refusal."""
    words = text.strip()
    if not words:
        return None
    try:
        await check_write(remote.place, words)
        return None
    except HTTPException as refusal:
        rows = await _rows(remote)
        row = rows.get(item_id)
        if row is None:
            raise_error(404, "deck_row_gone", "その行はもうありません", item=item_id)
        here = _config.MACHINE_NAME
        written = row.get("counterpart_tab")
        tab = None
        if isinstance(written, str) and written:
            machine, tab = machine_and_tab(written, keeper=remote.machine, machines=[here, *_config.AGENT_MESSAGE_PEERS])
            if machine != here:
                raise refusal
        place = _stand_in(remote)
        chosen = await talk_delivery.choose(place, item_id, tab, _tiers_holding(row, rows), may_place=True, fallback=False)
        if chosen is None:
            raise refusal
        answer = await talk_delivery.give(place, chosen, item_id=item_id, title=str(row.get("title") or ""), words=words, talk=None, keeper=remote.machine,
                                          send=True)
        return {"ok": True, **answer, "talk": None}


async def open_proposal_conversation(remote: RemoteBook, proposal_id: int) -> dict[str, Any]:
    """Open the conversation of the proposal `proposal_id` of the book `remote`: the tab that put it forward when it is a tab of this machine that is there, else the tab of its tier."""
    body = await _read(remote, YOUR_TURN_PATH)
    bundle = next((found for found in body.get("proposals", []) if found.get("book") == remote.name and found.get("id") == proposal_id), None)
    if bundle is None:
        raise_error(404, "deck_not_found", "その提案はありません", proposal=proposal_id)
    tab = _tab_of_this_machine(bundle.get("tab"))
    if tab is not None and tab_is_alive(tab):
        return await tab_opener.open_tab(tab)
    return await tab_opener.open_tab(await holder_tab([bundle.get("tier")], _stand_in(remote), proposal=proposal_id))
