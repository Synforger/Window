"""The doors of the talks as the machine that keeps the book runs them: the words written in the sheet of a row are kept and given to a tab
(`word_route.py` chooses it), words typed in the chat are kept, the talks are listed, and the answer another machine took is written.

Used by `routes/deck_operator.py`.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from backend._common import config as _config
from backend._common.errors import raise_error
from backend._common.state import sessions_meta
from backend.deck.book_declaration import BookDeclaration, RemoteBook
from backend.deck.doors import deck_wake, talk_delivery, talk_replies
from backend.deck.doors.row_places import peers_of
from backend.deck.doors.word_route import WordRoute
from backend.deck.doors.write_check import check_write
from backend.deck.item import Item
from backend.deck.relay import talk_carry
from backend.deck.rules.talk_party import machine_and_tab, written_for
from backend.deck.service import read_service, talk_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.talk import TALK_LEVELS, Talk, TalkState, TalkVia


def _words(text: str) -> str:
    words = text.strip()
    if not words:
        raise_error(400, "deck_message_empty", "送る文が空です")
    return words


async def _item(database: DeckDatabase, item_id: int, code: str = "deck_row_gone") -> Item:
    item = await asyncio.to_thread(read_service.get_item, database, item_id)
    if item is None:
        raise_error(404, code, "その行はもうありません", item=item_id)
    return item


async def send(declaration: BookDeclaration, database: DeckDatabase, item_id: int, text: str, screen: str) -> dict[str, Any]:
    """Send the words written in the sheet of the row `item_id` at the screen of the machine `screen`. Nothing is taken over in the book. `deck_message_empty` (400),
    `deck_row_gone` (404), `deck_no_conversation` (409), `deck_tab_unreachable` (503), the guard's refusal (403, for words that cross to another machine).
    → `{ok, tab, kept, talk, tab_name}` (`talk` None for a row that has no conversation)."""
    words = _words(text)
    item = await _item(database, item_id)
    talk = await asyncio.to_thread(talk_service.keep, database, item_id, words, TalkVia.SHEET, "") if item.level in TALK_LEVELS else None
    try:
        machine, answer = await WordRoute(declaration, database, item, words, screen, talk).give()
    except HTTPException as error:
        if talk is not None and not talk_delivery.may_have_arrived(error):
            await asyncio.to_thread(talk_service.drop, database, talk)
        raise
    if talk is not None:
        await asyncio.to_thread(talk_service.place, database, talk, written_for(machine, answer["tab"], _config.MACHINE_NAME), answer["tab_name"])
        deck_wake.changed(declaration.name)
    return {"ok": True, "tab": written_for(machine, answer["tab"], screen), "kept": answer["kept"], "talk": talk, "tab_name": answer["tab_name"]}


async def record_chat(declaration: BookDeclaration, database: DeckDatabase, item_id: int, text: str, tab: str, screen: str) -> dict[str, Any]:
    """Keep words that the operator typed in the chat of `tab` (a tab as the screen of `screen` writes it) as a talk of the row; nothing is sent.
    `deck_message_empty` (400), `deck_row_gone` / `deck_tab_gone` (404), `deck_no_talks` (409), the guard's refusal (403). → `{ok, talk}`."""
    words = _words(text)
    item = await _item(database, item_id)
    if item.level not in TALK_LEVELS:
        raise_error(409, "deck_no_talks", "会話を持つのはタスクと依頼だけです", item=item_id)
    here, peers = _config.MACHINE_NAME, peers_of(declaration)
    machine, bare = machine_and_tab(tab, keeper=screen, machines=[here, *peers])
    await check_write(declaration.place, words)
    if machine == here and bare not in sessions_meta:
        raise_error(404, "deck_tab_gone", f"そのタブはもうありません: {bare}", tab=bare)
    written = written_for(machine, bare, here)
    talk = await asyncio.to_thread(talk_service.keep, database, item_id, words, TalkVia.CHAT, written)
    try:
        if machine == here:
            answer = await talk_delivery.give(declaration, bare, item_id=item_id, title=item.title, words=words, talk=talk, keeper=None, send=False)
        else:
            answer = await talk_carry.deliver(RemoteBook(declaration.name, machine, declaration.place), item_id, {
                "tab": bare, "tiers": [], "title": item.title, "words": words, "talk": talk, "place": False, "fallback": False, "send": False})
    except HTTPException as error:
        if talk_carry.code_of(error) == talk_carry.TAB_UNREACHABLE:
            # the words are in the tab already and its answer cannot be taken: the talk says where it is
            await asyncio.to_thread(talk_service.finish, database, talk, TalkState.ELSEWHERE)
            deck_wake.changed(declaration.name)
            return {"ok": True, "talk": talk}
        await asyncio.to_thread(talk_service.drop, database, talk)
        if talk_carry.code_of(error) == talk_carry.NO_TAB:
            raise_error(404, "deck_tab_gone", f"そのタブはもうありません: {bare}", tab=bare)
        raise
    await asyncio.to_thread(talk_service.place, database, talk, written, answer["tab_name"])
    deck_wake.changed(declaration.name)
    return {"ok": True, "talk": talk}


def _shown(talk: Talk, screen: str, here: str, peers: list[str]) -> dict[str, Any]:
    # words that may have reached a machine that did not say which tab took them are kept as `<machine>:`, with no tab to name
    named = talk.tab if not talk.tab.endswith(":") else ""
    machine, tab = machine_and_tab(named, keeper=here, machines=peers)
    return {"id": talk.id, "words": talk.words, "sent_at": talk.sent_at, "via": talk.via.value, "tab": written_for(machine, tab, screen) if named else "",
            "tab_name": talk.tab_name, "state": talk.state.value, "reply": talk.reply, "replied_at": talk.replied_at}


async def list_talks(declaration: BookDeclaration, database: DeckDatabase, item_id: int, screen: str) -> dict[str, Any]:
    """The talks of a row, the oldest first, the tabs written as the screen of `screen` writes them."""
    await talk_replies.sweep(book=declaration.name, item=item_id)
    await _item(database, item_id, "deck_not_found")
    await asyncio.to_thread(talk_service.expire, database, item_id, talk_replies.WAIT_KEPT_SEC)
    talks = await asyncio.to_thread(talk_service.list_of, database, item_id)
    return {"talks": [_shown(talk, screen, _config.MACHINE_NAME, peers_of(declaration)) for talk in talks]}


async def take_reply(declaration: BookDeclaration, database: DeckDatabase, item_id: int, talk_id: int, state: TalkState, reply: str | None,
                     machine: str) -> dict[str, Any]:
    """Write the outcome the machine `machine` took for a talk of one of its tabs. The answer is judged here too."""
    talk = await asyncio.to_thread(talk_service.get, database, talk_id)
    if talk is None or talk.item_id != item_id:
        raise_error(404, "deck_not_found", "その会話はありません", item=item_id)
    if talk.tab.partition(":")[0] != machine:
        raise_error(403, "deck_relay_only", "その会話の返事を書けるのは、 そのタブが居る機械だけです")
    place: Path = declaration.place
    found = state
    if found is TalkState.ANSWERED and not (reply and await talk_replies.judged(place, reply)):
        found = TalkState.ELSEWHERE
    if await asyncio.to_thread(talk_service.finish, database, talk_id, found, reply if found is TalkState.ANSWERED else None):
        deck_wake.changed(declaration.name)
    return {"ok": True}
