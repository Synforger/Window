"""A notice a tab puts out to the tabs (`tabs deck notice add`): who may put one out (the tiers the configuration key `deck_notice_tiers` lists), what its words
must be, the guard's judgement of them as a write to the operator's own book, and the note handed to `change_notice.py` to keep, tell and carry. Used by `routes/deck.py`.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Sequence

from backend._common import config as _config
from backend._common.errors import raise_error
from backend.deck.doors import change_notice
from backend.deck.doors.caller import Caller
from backend.deck.doors.party import with_parties_resolved
from backend.deck.doors.tier_id import split_tier_id
from backend.deck.doors.write_check import check_write
from backend.deck.rules.change_notes import BY_COMMAND, ChangeNote, note_of
from backend.deck.rules.default_book import PERSONAL_BOOK
from backend.deck.store.book_declarations import read_declarations
from backend.terminal.tier import DEFAULT_TIER, TIERS_FOLDER, parse_tier

NOT_YOURS = "notice_not_yours"
INVALID = "deck_notice_invalid"
# How many characters of a random hex text tell apart the notices of one day.
ID_KEY_LENGTH = 8


async def post(caller: Caller, *, title: str, what: str, do: str, when: str | None = None, to: Sequence[str] | None = None,
               until: str | None = None) -> dict[str, Any]:
    """Put a notice out for the tab `caller`. → the notice as `change_notice.listed` gives it, after it was told. Nothing is kept for a call that is refused."""
    if caller.tier_id not in _config.DECK_NOTICE_TIERS:
        raise_error(403, NOT_YOURS, f"この段 ({caller.tier_id}) は知らせを出せません。 出せるのは、 この機械の設定 `deck_notice_tiers` にある段だけです。 何も置いていません",
                    tier=caller.tier_id)
    note = _note(caller, title=title, what=what, do=do, when=when, to=to, until=until)
    # The tier ids are judged with the words: they are written down and carried to the other machine as the words are.
    await check_write(_judged_place(), "\n".join((note.title, note.what, note.do, *note.to)))
    await asyncio.to_thread(change_notice.keep, note, by=caller.tab_id)
    await change_notice.spread(note)
    return next(found for found in await asyncio.to_thread(change_notice.listed) if found["id"] == note.id)


def _note(caller: Caller, *, title: str, what: str, do: str, when: str | None, to: Sequence[str] | None, until: str | None) -> ChangeNote:
    """The note of the words given, put out now. 400 `deck_notice_invalid` for words that make none."""
    now = datetime.now().astimezone()
    try:
        note = note_of({"id": f"{now.date().isoformat()}-notice-{uuid.uuid4().hex[:ID_KEY_LENGTH]}", "title": title, "what": what, "do": do, "when": when,
                        "to": [_tier_named(name, caller) for name in to or ()], "until": until, "at": now.isoformat(timespec="seconds"), "issued_by": BY_COMMAND})
    except ValueError as error:
        raise_error(400, INVALID, f"知らせを出せません: {error}")
    if note.until is not None and note.until < date.today():
        raise_error(400, INVALID, f"--until が過ぎた日です: {note.until.isoformat()}")
    return note


def _tier_named(name: str, caller: Caller) -> str:
    """The tier id `name` stands for, written as the names of who holds a row are (`me`, a tier id, `tiers/...`, a tab's id or name)."""
    found = with_parties_resolved({"assignee": name.strip()}, caller).get("assignee", "")
    parts = split_tier_id(found)
    if parts is None or parse_tier(parts[1]) != parts[1] or not (parts[1] == DEFAULT_TIER or parts[1].startswith(f"{TIERS_FOLDER}/")):
        raise_error(400, INVALID, f"--to の段が読めません: {name}")
    return found


def _judged_place() -> Path:
    """The place the words are judged for: that of the operator's own book (kept here or on the other machine), since a notice goes to tabs of every tier."""
    declared = read_declarations()
    book = declared.find(PERSONAL_BOOK) or declared.find_remote(PERSONAL_BOOK)
    if book is None:
        raise_error(404, "deck_unknown_book", f"その帳面はありません: {PERSONAL_BOOK}", book=PERSONAL_BOOK)
    return book.place
