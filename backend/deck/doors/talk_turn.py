"""What the rows of a tab's conversation record say about words that were given to the tab: whether they entered the conversation, the last answer of
the turn that read them, and whether that turn is over.

Words have entered when a user's row or a queued one that was read midway (`queued_command`) holds them; a row that only queues them does not count.
The turn that read them goes on over the calls of its tools, the messages and notices that cut in while it runs, and, after a usage limit stopped it,
the turn that carries it on. It is broken off by an interrupt, and by a cancelled continuation. Another turn has started when a prompt follows a turn
that had ended. It reads no file: it takes rows already parsed, the oldest first. It is a door and not a rule because what a row of a conversation is
belongs to the tabs' side. Used by `doors/talk_replies.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from backend.deck.doors.turn_state import TurnState
from backend.deck.talk import TalkVia
from backend.jsonl.jsonl_predicates import is_client_message, is_sidechain, unwrap_pasted
from backend.jsonl.jsonl_tail import parse_jsonl_timestamp
from backend.routes.agent_messages import entered_text

ENQUEUE = "enqueue"


@dataclass(frozen=True, slots=True)
class TurnRead:
    """The turn that read the words: `row_id` of the row that holds them, `reply` the text of its last answer so far, `is_ended` the record shows
    the turn over, `is_followed` another turn started after it, `is_broken` it was broken off."""

    row_id: str
    reply: str
    is_ended: bool
    is_followed: bool
    is_broken: bool


def _squeezed(text: str) -> str:
    return " ".join(unwrap_pasted(text).split())


def _words_row(rows: Sequence[dict], needle: str, via: str, since: float, used: frozenset[str]) -> int | None:
    """The place of the newest row that the words entered with; None when they have not, or were queued again after it."""
    found: int | None = None
    for place, row in enumerate(rows):
        if is_sidechain(row):
            continue
        if row.get("type") == "queue-operation":
            if via == TalkVia.CHAT and row.get("operation") == ENQUEUE and needle in _squeezed(str(row.get("content") or "")):
                found = None
            continue
        text = entered_text(row)
        if text is None or needle not in _squeezed(text) or (via == TalkVia.CHAT and is_client_message(text)) or str(row.get("uuid") or "") in used:
            continue
        stamp = parse_jsonl_timestamp(row.get("timestamp"))
        if stamp is None or stamp >= since:
            found = place
    return found


def read_turn(rows: Sequence[dict], *, needle: str, via: str, since: float, used: frozenset[str] = frozenset()) -> TurnRead | None:
    """The turn that read the words marked by `needle` (given by `via`), among the rows written at or after `since` (unix seconds) that no talk
    has taken (`used`); None when the words have not entered the conversation."""
    place = _words_row(rows, _squeezed(needle), via, since, used)
    if place is None:
        return None
    turn = TurnState()
    for row in rows[place + 1:]:
        if is_sidechain(row):
            continue
        turn.take(row)
        if turn.is_closed:
            break
    return TurnRead(str(rows[place].get("uuid") or ""), turn.reply, turn.is_ended or turn.is_followed, turn.is_followed, turn.is_broken)
