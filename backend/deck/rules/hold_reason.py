"""Why a row the operator asked for is held back (`hold_reason`): which write of a tab has to say it, what is wrong with the words, and when a row read shows it.
A tab says it in the same write that puts such a task into `waiting` or `someday`, or moves its start or its due day to a later day than today; a reason written
before does not count. Pure. Used by `service/hold_reason_service.py` and `doors/row_view.py`.
"""
from __future__ import annotations

from datetime import date

from backend.deck.item import Item
from backend.deck.rules.dates import parse_date
from backend.deck.rules.question_rules import holds_asked_question
from backend.deck.rules.readable_words import unreadable_problems
from backend.deck.rules.required_fields import is_blank
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, Level, State
from backend.deck.writer import CLIENT_WRITER_ID, Writer

#: The states a row is held in.
HOLDING_STATES = frozenset({State.WAITING, State.SOMEDAY})
#: The days that, moved past today, hold a row back.
HOLDING_DAYS = ("start_planned", "due")


def _is_later(day: str | None, today: date) -> bool:
    found = parse_date(day)
    return found is not None and found > today


def _is_a_tab(writer: Writer) -> bool:
    """Whether a tab wrote: not the operator, not Deck's own look at the machine, not the client moving rows into the book."""
    return not (writer.is_human or writer.is_check or writer.id == CLIENT_WRITER_ID)


def holds_back(before: Item | None, after: Item, today: date) -> bool:
    """Whether the write that makes `after` out of `before` (`None` for a row that is made) holds the row back: it enters `waiting` or `someday`, or its start
    or its due day changes to a day after `today`."""
    if after.state in HOLDING_STATES and (before is None or before.state is not after.state):
        return True
    return any(_is_later(getattr(after, name), today) and (before is None or getattr(before, name) != getattr(after, name)) for name in HOLDING_DAYS)


def hold_reason_problems(before: Item | None, after: Item, *, writer: Writer, asked_by_operator: bool, given: str | None, today: date) -> list[str]:
    """What is wrong with the write of `writer` that makes `after` out of `before`, where `given` is the reason this write carries (None when it carries none)
    and `asked_by_operator` says that the record holds the row as asked for by the operator (a row that keeps the words of the request counts too):
    `missing_field:hold_reason`, or `unreadable_words:hold_reason:<words>` for a reason the operator cannot read. A question put to the operator is its own
    reason; a proposal, a task of the operator's and a row of another level are not asked."""
    if not _is_a_tab(writer):
        return []
    if not is_blank(given):
        return unreadable_problems({"hold_reason": given})
    asked = asked_by_operator or not is_blank(after.request_text)
    if not asked or after.level is not Level.TASK or after.state is State.PROVISIONAL or after.assignee == OPERATOR:
        return []
    if holds_asked_question(after) or not is_blank(after.question_due):
        return []
    return ["missing_field:hold_reason"] if holds_back(before, after, today) else []


def shown_hold_reason(item: Item, today: date) -> str | None:
    """The reason a row read shows: the one kept, while the row is open and is waiting, put away for someday, or starts or is due after `today`; else None."""
    if item.state in CLOSED_STATES:
        return None
    held = item.state in HOLDING_STATES or any(_is_later(getattr(item, name), today) for name in HOLDING_DAYS)
    return item.hold_reason if held and not is_blank(item.hold_reason) else None
