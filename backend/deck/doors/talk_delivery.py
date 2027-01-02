"""What one machine does with words for a tab of its own: chooses the tab, notes that an answer is waited for, and types the words as the operator's
(`send`: as they are, with a line that names the row, when the guard of this machine reads that line, `row_line_guard.py`; else in the envelope of a
message), or only watches for the answer to words the operator typed in the chat. The machine that keeps the book calls it for its own tabs
(`doors/talk_sending.py`) and takes it as a carried call for a tab of the other machine (`routes/deck_operator.py`).
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any, Sequence

from fastapi import HTTPException

from backend._common.errors import raise_error
from backend._common.main_tab import main_tab_of
from backend._common.state import sessions_meta
from backend._common.typed_words import with_row_line
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors import talk_record, talk_replies
from backend.deck.doors.row_line_guard import guard_reads_row_line
from backend.deck.doors.talk_outbox import may_have_arrived
from backend.deck.doors.tier_holder import holder_tab, named_tab
from backend.deck.store import talk_waits
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.talk_waits import TalkWait
from backend.deck.talk import TalkVia
from backend.jsonl.jsonl_predicates import AGENT_MESSAGE_OPENING, agent_envelope
from backend.routes.agent_messages import deliver_or_keep
from backend.terminal.routes import before_person_words, note_person_words

# The name and the reply address the envelope of the operator's words carries: Deck is the sender, and there is no tab to answer to (the tab answers in its own conversation).
SENDER_TITLE = "Deck"
SENDER_SESSION = "operator"
#: How far the clock of a row of the record may be behind the time the words were given to it.
SHEET_SLACK_SEC = 2.0
#: How long before a keeping of the chat its words may have been typed (the keeping may come late).
CHAT_LOOKBACK_SEC = 600.0


async def choose(place: BookDeclaration, item_id: int, tab: str | None, tiers: Sequence[str], *, may_place: bool, fallback: bool) -> str | None:
    """The tab of this machine that gets the words: `tab` when it is there (the main tab for a fork, also one that was closed), else a tab of a tier the row names (`tiers`; one is placed when
    `may_place`), else, with `fallback`, whichever tab `tier_holder.py` gives a row (409 `deck_no_conversation` when none). None when none of these."""
    if tab is not None and (main := main_tab_of(tab)) in sessions_meta:
        return main
    if fallback:
        return await holder_tab(list(tiers), place, item=item_id)
    return await named_tab(list(tiers), place, may_place=may_place)


def _envelope(place: BookDeclaration, item_id: int, title: str, words: str) -> str:
    about = (f"Deck の行 {item_id}『{title}』(帳面 {place.name}) の 1 枚から、 操作者が書いて送りました。 操作者の言葉は <operator-said> の中です。 "
             f"行の中身は `tabs deck show {item_id} --book {place.name}` で読めます")
    return agent_envelope(AGENT_MESSAGE_OPENING, SENDER_TITLE, SENDER_SESSION, about, operator_said=words)


def _book_for_delivery(book: str, machine: str) -> tuple[BookDeclaration, str | None]:
    """The book words carried from `machine` are about, as the doors that place a tab read it, and who keeps it (None: this machine): a book kept here,
    or one that `machine` keeps (403 `deck_relay_only` for one kept on a third machine)."""
    declared = read_declarations()
    if (declaration := declared.find(book)) is not None:
        return declaration, None
    if (remote := declared.find_remote(book)) is None:
        raise_error(404, "deck_unknown_book", f"その帳面はありません: {book}", book=book)
    if remote.machine != machine:
        raise_error(403, "deck_relay_only", "その帳面を持つ機械からの呼びだけを受けます", book=book)
    return BookDeclaration(remote.name, remote.place, remote.place, None), machine


async def receive(book: str, item_id: int, machine: str, body: dict[str, Any]) -> dict[str, Any]:
    """The delivery the machine `machine` carried here (`talk_carry.py`): choose a tab of this machine for the row `item_id` and give it the words, or,
    with no words, only say which tab it would be. 409 `deck_no_conversation` when this machine has none of the tabs asked for."""
    place, keeper = _book_for_delivery(book, machine)
    tab = await choose(place, item_id, body["tab"], body["tiers"], may_place=body["place"], fallback=body["fallback"])
    if tab is None:
        raise_error(409, "deck_no_conversation", "この行を渡せるタブが、 この機械にありません", book=book, item=item_id)
    if body["words"] is None:
        answer = {"tab": tab, "tab_name": sessions_meta[tab].title if tab in sessions_meta else "", "kept": False}
    else:
        answer = await give(place, tab, item_id=item_id, title=body["title"], words=body["words"], talk=body["talk"], keeper=keeper, send=body["send"])
    return {"ok": True, **answer}


async def give(place: BookDeclaration, tab: str, *, item_id: int, title: str, words: str, talk: int | None, keeper: str | None,
               send: bool) -> dict[str, Any]:
    """Type `words` into `tab` as the operator's (`send`), or take them as typed there already; with `talk` (a number of the book `place`, kept by
    `keeper`, None: this machine) the tab's answer is waited for. → `{tab, tab_name, kept}`."""
    via = TalkVia.SHEET if send else TalkVia.CHAT
    bare = send and await asyncio.to_thread(guard_reads_row_line)
    text = words
    if send:
        text = with_row_line(words, place.name, item_id) if bare else _envelope(place, item_id, title, words)
    wait = None
    if talk is not None:
        since = time.time() - (SHEET_SLACK_SEC if send else CHAT_LOOKBACK_SEC)
        wait = TalkWait(uuid.uuid4().hex, place.name, item_id, talk, tab, keeper, text, via.value, since)
        if not send:
            wait.conversation = talk_record.conversation_of(tab)
        talk_waits.keep(wait)
    answer: dict[str, Any] = {}
    if send:
        before = before_person_words(tab)
        try:
            answer = await deliver_or_keep(tab, text)
        except HTTPException as error:
            if wait is not None and not may_have_arrived(error):
                talk_waits.remove(wait.key)
            raise
        # typed bare they are read as the operator's words, so what waits for those (a rollover) waits for these too; the record never
        # holds such words for an envelope, and a wait for them would not end
        if bare:
            note_person_words(tab, text, answer, before)
        held = any(answer.get(name) for name in ("kept", "queued", "held"))
        # words that are typed later may land in a later conversation, so only words typed now are tied to the one the tab is in
        if wait is not None and not held and (kept := talk_waits.read(wait.key)) is not None and not kept.claimed:
            kept.conversation = talk_record.conversation_of(tab)
            talk_waits.keep(kept)
    elif wait is not None:
        await talk_replies.look_back(wait)
    return {"tab": tab, "tab_name": sessions_meta[tab].title if tab in sessions_meta else "", "kept": bool(answer.get("kept"))}
