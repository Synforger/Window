"""Which rows Deck's own look at the machines is for, and whom a row it closed is told, pure: whether a row with a `done_check` is looked at now
(`is_looked_at`), whether Deck already closed it by the check it still has (`was_closed_by_this_check`) and the notices of a close of a task a tier holds
(`holder_notices`). Used by `service/check_service.py`.
"""
from __future__ import annotations

from typing import Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.notice import Notice
from backend.deck.rules.done_check_rules import PEER_HAS_COMMIT, DoneCheck, takes_peer_check
from backend.deck.rules.question_rules import waits_on_operator
from backend.deck.rules.request_recheck import OPEN_STATES, is_rechecked
from backend.deck.vocabulary import EventKind, NoticeKind, State
from backend.deck.writer import CHECK_WRITER_ID

# The name of the field in the line of the record that says it was written.
CHECK_FIELD = "done_check"


def is_looked_at(item: Item, check: DoneCheck) -> bool:
    """Whether the row is one `check` may close now. A kind that looks at this machine is for an open task of the operator's. `peer_has_commit` is also for an open
    task of a tier, unless it waits for an answer of the operator's or needs a human's answer: what a machine sees is not that answer. A provisional row and one put
    away for someday are never looked at. What the row needs first is not judged here (the caller holds the lines)."""
    if check.kind != PEER_HAS_COMMIT or item.is_operators_task:
        return is_rechecked(item)
    return takes_peer_check(item) and item.state in OPEN_STATES and not waits_on_operator(item) and not item.needs_human


def was_closed_by_this_check(events: Sequence[Event]) -> bool:
    """Whether Deck closed the row and its check was not written since (`events` of the row, oldest first): a row that was opened again is not closed a second time
    by the same check, and is looked at again once the check is written anew."""
    for event in reversed(events):
        if CHECK_FIELD in event.payload:
            return False
        if event.kind is EventKind.STATE_CHANGED and event.writer_id == CHECK_WRITER_ID and event.payload.get("to") == State.DONE.value:
            return True
    return False


def holder_notices(closed: Item, proof: str, others: Sequence[Notice]) -> tuple[Notice, ...]:
    """The notices of the close of a task a tier holds: `checked` to that tier, and `others` (the rows that waited for it). A tier that is told of a row that may
    go on is told that alone."""
    if any(notice.kind is NoticeKind.UNBLOCKED and notice.to == closed.assignee for notice in others):
        return tuple(others)
    return (Notice(NoticeKind.CHECKED, closed.assignee or "", closed.id or 0, proof), *others)
