"""A talk: one sentence of the operator's about a row that was given to a tab, how far it got, and the one answer of that tab. The book keeps it
(`store/talk_rows.py`); only the doors of the operator's screen read it. Used by `service/talk_service.py` and the doors of the talks."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from backend.deck.vocabulary import Level

#: The levels of the rows whose conversation the chat's words are kept in (the words of the sheet are kept for a row of any level).
TALK_LEVELS = (Level.TASK,)


class TalkVia(StrEnum):
    SHEET = "sheet"
    CHAT = "chat"


class TalkState(StrEnum):
    #: The words are kept and on their way into the tab.
    SENDING = "sending"
    #: The words are in the tab (or kept for it) and its answer is waited for.
    WAITING = "waiting"
    ANSWERED = "answered"
    #: The answer is in the tab's conversation and is not copied to the book.
    ELSEWHERE = "elsewhere"
    #: The words did not get into the tab.
    FAILED = "failed"
    #: The words may be in the tab: nothing says whether they arrived.
    UNSURE = "unsure"


#: The states of words the operator may send again: they are not known to be in the tab.
UNSENT_STATES = (TalkState.FAILED, TalkState.UNSURE)
#: The `reason` of a waiting talk whose words are kept for a tab that cannot take them yet.
KEPT_REASON = "kept"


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
    #: Why the words of a `failed` or `unsure` talk are not known to be in the tab (the code of the refusal), `KEPT_REASON`, else empty.
    reason: str = ""
    #: When the operator saw the answer, None while they have not.
    seen_at: str | None = None

    @property
    def is_unseen(self) -> bool:
        """Whether this is an answer to words sent from a row that the operator has not seen (words typed in a chat are answered in front of them)."""
        return self.state is TalkState.ANSWERED and self.via is TalkVia.SHEET and self.seen_at is None
