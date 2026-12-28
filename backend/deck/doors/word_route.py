"""The way of one sentence written in the sheet of a row to a tab, as the machine that keeps the book chooses it.

Words go to the machine of the row's tab or tier. The row's own tab first, wherever it is; then a tab of a tier the row names (one that is there
before one that is placed; the screen's machine before the others); and only when no machine has any of them, the tab the screen's machine would give
the row (`tier_holder.py`). A machine that does not answer refuses the words rather than letting another tab take them. A book inside a boundary
never leaves this machine. Words handed to another machine than the screen's and this one are judged by the guard first; the screen's machine judges
what it carries here itself (`routes/deck_operator.py`).

Used by `doors/talk_sending.py`.
"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import HTTPException

from backend._common import config as _config
from backend._common.state import sessions_meta
from backend.deck.book_declaration import BookDeclaration, RemoteBook
from backend.deck.doors import talk_delivery
from backend.deck.doors.row_places import peers_of, tiers_holding
from backend.deck.doors.write_check import check_write
from backend.deck.item import Item
from backend.deck.relay import talk_carry
from backend.deck.rules.talk_party import machine_and_tab
from backend.deck.service import talk_service
from backend.deck.store.deck_database import DeckDatabase

#: The refusals of a peer that was only asked whether it holds a tier: it does not have this book, its version has no such door, or it takes no
#: words from this machine.
NOT_HOLDING_CODES = ("deck_peer_book_not_given", "deck_peer_version_old", "deck_relay_not_trusted")


class WordRoute:
    """One sentence on its way to a tab: the row, the talk that keeps it (None for a row that has no conversation) and the machines."""

    def __init__(self, declaration: BookDeclaration, database: DeckDatabase, item: Item, words: str, screen: str, talk: int | None) -> None:
        self.declaration, self.database, self.item, self.words, self.screen, self.talk = declaration, database, item, words, screen, talk
        self.here = _config.MACHINE_NAME
        self.tiers = tiers_holding(database, item)
        self.peers = peers_of(declaration)
        self.is_judged = False

    async def on(self, machine: str, *, tab: str | None = None, may_place: bool = False, fallback: bool = False) -> dict[str, Any] | None:
        """Give the words to a tab of `machine`. → `{tab, tab_name, kept}`, None when that machine has no tab of these."""
        if machine == self.here:
            found = await talk_delivery.choose(self.declaration, self.item.id or 0, tab, self.tiers, may_place=may_place, fallback=fallback)
            if found is None:
                return None
            await self._note(machine, found, sessions_meta[found].title if found in sessions_meta else "")
            return await talk_delivery.give(self.declaration, found, item_id=self.item.id or 0, title=self.item.title, words=self.words,
                                            talk=self.talk, keeper=None, send=True)
        if machine != self.screen and not self.is_judged:
            await check_write(self.declaration.place, self.words)
            self.is_judged = True
        await self._note(machine, "", "")
        try:
            return await talk_carry.deliver(RemoteBook(self.declaration.name, machine, self.declaration.place), self.item.id or 0, {
                "tab": tab, "tiers": self.tiers, "title": self.item.title, "words": self.words, "talk": self.talk, "place": may_place,
                "fallback": fallback, "send": True})
        except HTTPException as error:
            if talk_carry.code_of(error) == talk_carry.NO_TAB and not fallback:
                return None
            raise

    async def give(self) -> tuple[str, dict[str, Any]]:
        """→ (the machine of the tab, its answer)."""
        counterpart = self.item.counterpart_tab
        if counterpart:
            machine, tab = machine_and_tab(counterpart, keeper=self.here, machines=self.peers)
            if machine != self.here or tab in sessions_meta:
                if (answer := await self.on(machine, tab=tab, may_place=True)) is not None:
                    return machine, answer
        down: dict[str, HTTPException] = {}
        order = [name for name in dict.fromkeys([self.screen, self.here, *self.peers]) if name == self.here or name in self.peers]
        for may_place in (False, True):
            for machine in order:
                if machine in down:
                    continue
                try:
                    answer = await self.on(machine, may_place=may_place)
                except HTTPException as error:
                    code = talk_carry.code_of(error)
                    if machine == self.here or code not in (talk_carry.TAB_UNREACHABLE, *NOT_HOLDING_CODES):
                        raise
                    if code == talk_carry.TAB_UNREACHABLE:
                        down[machine] = error
                    continue
                if answer is not None:
                    return machine, answer
        if down:
            raise next(iter(down.values()))     # the machine that does not answer may hold the row: no other tab takes the words
        last = self.screen if self.screen in order else self.here
        answer = await self.on(last, fallback=True)
        assert answer is not None, "a fallback answers a tab or refuses"
        return last, answer

    async def _note(self, machine: str, tab: str, name: str) -> None:
        if self.talk is not None:
            await asyncio.to_thread(talk_service.place, self.database, self.talk, f"{machine}:{tab}" if machine != self.here else tab, name)
