"""Finds the conversation a row of the operator's is talked about in when the operator presses "to the conversation", the one door of
that press. No fork is made: the conversation is the tab that asked the question when it is there (a sleeping one is woken), else the tab of a tier, which is opened as `tabs open`
opens a tier tab when it was closed: for a task the tier that holds it, for a row above the tasks (a theme, a milestone, a PJ) its own owner first and then the tiers of
the row it is under (`tier_tab_for_talk`). The tab that asked the question is left to its work: the screen only
moves to it, and the operator reads what the row says on the card above and in `tabs deck show` / `tabs deck record`, which the tab reads when the operator comes. When the row is an open question (a task that waits on the operator) or a task of theirs, and its
tab is gone, the tier tab takes the row over (it becomes the row's counterpart; no message is sent, since the operator's input field already holds the sentence that names the row, and the tab reads the row with `tabs deck show`); a row that is no open question (answered, done or
cancelled) is not handed over: the tier tab is only opened. The door answers as soon as the tab is decided; starting its claude goes on in the background
(`tab_opener.py`). A row whose tab is one of another machine is neither opened nor handed over here: the screen is given the page of its
conversation in that machine's client (`peer_books.talk_url`), once that machine says the tab is there. A tier that cannot be had (its agent is not started here, its folder lost it) is replaced by the tiers above it, then by the tier that holds the place of the book,
and then by the `normal` of an agent of the book (`tier_holder.py`); a row is refused (`deck_no_conversation`) only when this machine has none, so a question is
never left with no door to a conversation. The words the operator writes in the open sheet of a row go by `talk_sending.py`. Used by `routes/deck_operator.py`, and
`tier_tab_for_talk` by `relay/remote_conversation.py`.
"""
from __future__ import annotations

import asyncio

from backend._common import config as _config
from backend._common.errors import raise_error
from backend._common.state import sessions_meta
from backend.deck.book_declaration import BookDeclaration, RemoteBook
from backend.deck.doors import peer_books, tab_opener
from backend.deck.doors.caller import OPERATOR_WRITER
from backend.deck.doors.row_places import peers_of, tiers_holding
from backend.deck.doors.tier_holder import holder_tab, named_tab
from backend.deck.item import Item
from backend.deck.relay import talk_carry
from backend.deck.rules.question_rules import is_open_question
from backend.deck.rules.talk_party import machine_and_tab
from backend.deck.service import item_service, read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import CLOSED_STATES, Level, State


async def open_row_conversation(declaration: BookDeclaration, database: DeckDatabase, item_id: int) -> dict:
    """Open the conversation of the row `item_id`. → `tab_opener.open_tab`'s answer for the tab it moves to, with `taken_over` true
    when an open row was handed to another tab than its own; for a tab of another machine, `{ok, machine, url}` (the page of its conversation
    there), with nothing opened and the row's tab as it was. A machine that does not answer is 503 `deck_tab_unreachable`."""
    item = await asyncio.to_thread(read_service.get_item, database, item_id)
    if item is None:
        raise_error(404, "deck_row_gone", "その行はもうありません", item=item_id)
    if item.counterpart_tab:
        machine, tab = machine_and_tab(item.counterpart_tab, keeper=_config.MACHINE_NAME, machines=peers_of(declaration))
        if machine != _config.MACHINE_NAME:
            if await talk_carry.has_tab(RemoteBook(declaration.name, machine, declaration.place), item_id, tab):
                return {"ok": True, "machine": machine, "url": peer_books.talk_url(machine, declaration.name, item_id, item.title)}
        elif tab in sessions_meta:
            return {**await tab_opener.open_tab(tab), "taken_over": False}
    holding = await asyncio.to_thread(tiers_holding, database, item)
    source = await tier_tab_for_talk(declaration, level=item.level, owner=item.owner, holding=holding, item=item_id)
    opened = await tab_opener.open_tab(source)
    open_to_the_operator = item.is_operators_task and item.state not in CLOSED_STATES and item.state is not State.PROVISIONAL
    if not (is_open_question(item) or open_to_the_operator):
        return {**opened, "taken_over": False}
    await asyncio.to_thread(item_service.update_item, database, OPERATOR_WRITER, item_id, {"counterpart_tab": source})
    return {**opened, "taken_over": True}


async def tier_tab_for_talk(declaration: BookDeclaration, *, level: str, owner: str | None, holding: list[str], item: int) -> str:
    """The tab of the tier the row `item` is talked about with. A row above the tasks goes to its own `owner`, before the tiers of the row it is under. Else (a task, or
    an owner that has no tab here and can have none) the tiers `holding` the row, a tier above them, the tier that holds the place of the book or an agent of the book
    (`tier_holder.py`). A tab is placed (a tier tab, as `tabs open <tier>` does) when it is closed."""
    if level != Level.TASK and owner:
        if (tab := await named_tab([owner], declaration, may_place=True)) is not None:
            return tab
    return await holder_tab(holding, declaration, item=item)
