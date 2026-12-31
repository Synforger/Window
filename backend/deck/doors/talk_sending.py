"""The doors of the talks as the machine that keeps the book runs them: the words written in the sheet of a row are kept, the door answers, and they
are given to a tab in the background (`word_route.py` chooses it, `talk_outbox.py` delivers); words that did not get through are sent again when the
operator asks; words typed in the chat are kept, the talks are listed, and the answer another machine took is written.

Used by `routes/deck_operator.py`.
"""
from __future__ import annotations

import asyncio
import functools
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from backend._common import config as _config
from backend._common.errors import raise_error
from backend._common.state import sessions_meta
from backend.deck.book_declaration import BookDeclaration, RemoteBook
from backend.deck.doors import deck_wake, talk_delivery, talk_outbox, talk_replies
from backend.deck.doors.row_places import peers_of
from backend.deck.doors.word_route import WordRoute
from backend.deck.doors.write_check import check_write
from backend.deck.item import Item
from backend.deck.relay import talk_carry
from backend.deck.rules.talk_party import machine_and_tab, written_for
from backend.deck.service import read_service, talk_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.talk import TALK_LEVELS, UNSENT_STATES, Talk, TalkState, TalkVia


#: The refusal of a second sending and of a delete, for words that are not waiting for either.
NOT_UNSENT = (409, "deck_talk_not_unsent", "この言葉は、 届いたか送っている途中です")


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


def _sent(declaration: BookDeclaration, database: DeckDatabase, route: WordRoute, machine: str, tab: str, tab_name: str, talk: int) -> dict[str, Any]:
    """Start the delivery of a talk that was put on its way, and answer the door."""
    talk_outbox.post(declaration, database, talk, functools.partial(route.give, machine, tab, talk))
    deck_wake.changed(declaration.name)
    return {"ok": True, "tab": written_for(machine, tab, route.screen), "kept": False, "talk": talk, "tab_name": tab_name}


async def send(declaration: BookDeclaration, database: DeckDatabase, item_id: int, text: str, screen: str) -> dict[str, Any]:
    """Keep the words written in the sheet of the row `item_id` at the screen of the machine `screen` and answer; they are given to the tab after
    that, and the talk says what came of it. Nothing is taken over in the book. What is refused here keeps no talk: `deck_message_empty` (400),
    `deck_row_gone` (404), `deck_no_conversation` (409), `deck_tab_unreachable` (503), the guard's refusal (403, for words that cross to another
    machine). → `{ok, tab, kept, talk, tab_name}` (`kept` False: it is not known yet; the talk says it)."""
    words = _words(text)
    item = await _item(database, item_id)
    route = WordRoute(declaration, database, item, words, screen)
    machine, found = await route.find()
    tab, tab_name = found["tab"], found["tab_name"]
    written = written_for(machine, tab, _config.MACHINE_NAME)
    talk = await asyncio.to_thread(talk_outbox.keep, declaration.name, database, item_id, words, written, tab_name)
    return _sent(declaration, database, route, machine, tab, tab_name, talk)


async def send_again(declaration: BookDeclaration, database: DeckDatabase, item_id: int, talk_id: int, screen: str) -> dict[str, Any]:
    """Send once more the words of a talk that are not known to be in a tab, as `send` does; they stay as they are when they are refused.
    `deck_not_found` (404), `deck_talk_not_unsent` (409: they arrived, or are on their way already), else the refusals of `send`."""
    talk = await _talk_of(database, item_id, talk_id)
    if talk.state not in UNSENT_STATES:
        raise_error(*NOT_UNSENT)
    item = await _item(database, item_id)
    route = WordRoute(declaration, database, item, talk.words, screen)
    machine, found = await route.find()
    if machine != _config.MACHINE_NAME:
        await check_write(declaration.place, talk.words)      # the screen that asks again has not seen the words, so it has not judged them
    tab, tab_name = found["tab"], found["tab_name"]
    written = written_for(machine, tab, _config.MACHINE_NAME)
    if not await asyncio.to_thread(talk_outbox.keep_again, declaration.name, database, talk_id, written, tab_name):
        raise_error(*NOT_UNSENT)
    talk_replies.forget_waits(declaration.name, item_id, talk_id)
    return _sent(declaration, database, route, machine, tab, tab_name, talk_id)


async def discard(declaration: BookDeclaration, database: DeckDatabase, item_id: int, talk_id: int) -> dict[str, Any]:
    """Delete the words of a talk that are not known to be in a tab, without sending them. `deck_not_found` (404), `deck_talk_not_unsent` (409). → `{ok}`."""
    if not await asyncio.to_thread(talk_service.discard, database, item_id, talk_id):
        await _talk_of(database, item_id, talk_id)
        raise_error(*NOT_UNSENT)
    talk_replies.forget_waits(declaration.name, item_id, talk_id)
    return {"ok": True}


async def _talk_of(database: DeckDatabase, item_id: int, talk_id: int) -> Talk:
    """The talk `talk_id` of the row `item_id`; `deck_not_found` (404) when the row has no such talk."""
    talk = await asyncio.to_thread(talk_service.get, database, talk_id)
    if talk is None or talk.item_id != item_id:
        raise_error(404, "deck_not_found", "その会話はありません", item=item_id)
    return talk


async def record_chat(declaration: BookDeclaration, database: DeckDatabase, item_id: int, text: str, tab: str, screen: str) -> dict[str, Any]:
    """Keep words that the operator typed in the chat of `tab` (a tab as the screen of `screen` writes it) as a talk of the row; nothing is sent.
    `deck_message_empty` (400), `deck_row_gone` / `deck_tab_gone` (404), `deck_no_talks` (409), the guard's refusal (403). → `{ok, talk}`."""
    words = _words(text)
    item = await _item(database, item_id)
    if item.level not in TALK_LEVELS:
        raise_error(409, "deck_no_talks", "会話を持つのはタスクだけです", item=item_id)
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
            "tab_name": talk.tab_name, "state": talk.state.value, "reply": talk.reply, "replied_at": talk.replied_at, "reason": talk.reason,
            "unseen": talk.is_unseen}


async def list_talks(declaration: BookDeclaration, database: DeckDatabase, item_id: int, screen: str) -> dict[str, Any]:
    """The talks of a row, the oldest first, the tabs written as the screen of `screen` writes them."""
    await talk_replies.sweep(book=declaration.name, item=item_id)
    await _item(database, item_id, "deck_not_found")
    if await asyncio.to_thread(talk_outbox.settle, declaration.name, database):
        deck_wake.changed(declaration.name)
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
    kept = reply if found is TalkState.ANSWERED else None
    if await asyncio.to_thread(talk_service.finish, database, talk_id, found, kept, is_arrival_known=state is TalkState.ANSWERED):
        deck_wake.changed(declaration.name)
    return {"ok": True}
