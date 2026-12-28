"""A talk: one sentence of the operator's about a row that was given to a tab, and the one answer of that tab. The book keeps it
(`store/talk_rows.py`); only the doors of the operator's screen read it. Used by `service/talk_service.py` and the doors of the talks."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from backend.deck.vocabulary import Level

#: The levels of the rows that hold a conversation of their own.
TALK_LEVELS = (Level.TASK, Level.SUBTASK)


class TalkVia(StrEnum):
    SHEET = "sheet"
    CHAT = "chat"


class TalkState(StrEnum):
    WAITING = "waiting"
    ANSWERED = "answered"
    #: The answer is in the tab's conversation and is not copied to the book.
    ELSEWHERE = "elsewhere"


@dataclass(frozen=True, slots=True)
class Talk:
    """`tab` is the id of a tab of the machine that keeps the book, or `<machine>:<id>` for a tab of another one."""

    id: int
    item_id: int
    words: str
    sent_at: str
    via: TalkVia
    tab: str
    tab_name: str
    state: TalkState
    reply: str | None = None
    replied_at: str | None = None
