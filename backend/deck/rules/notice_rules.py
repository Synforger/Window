"""Which owed notices say what the operator settled, and which are not worth sending any more, judged from their rows as they are now. Pure. Used by
`doors/notice_sender.py`, `doors/notice_heir.py`, `doors/notice_relay/notice_take.py` and `rules/stall_digest.py`.
"""
from __future__ import annotations

from typing import Collection, Mapping

from backend.deck.item import Item
from backend.deck.notice import Notice
from backend.deck.rules import run_state
from backend.deck.rules.notices import together_of
from backend.deck.rules.request_recheck import recheck_day
from backend.deck.vocabulary import CLOSED_STATES, NoticeKind, State

#: What the operator settled for a tab that asked: an answer, a "did it", the decision or the taking back of a proposal, a decision that was refused. It reaches the tier of that tab
#: when the tab is closed, and it is never dropped for the state of its row (a "did it" is about a row it closed).
RESULT_KINDS = frozenset({NoticeKind.ANSWERED, NoticeKind.DID, NoticeKind.DECIDED, NoticeKind.WITHDRAWN, NoticeKind.REFUSED})

# What asks the reader to work on its row: of no use once the row moved on.
_ASKS_FOR_WORK = frozenset({NoticeKind.ASSIGNED, NoticeKind.UNBLOCKED, NoticeKind.NEXT_CHECK, NoticeKind.DUE_FOLLOW, NoticeKind.RECHECK})
_STARTS_ROWS = frozenset({NoticeKind.RUN_START, NoticeKind.RUN_NUDGE})


def rows_of(notice: Notice) -> list[int]:
    """The rows a notice is about: the ones its list names for a start of a run or for rows freed together, else its row."""
    if notice.kind in _STARTS_ROWS:
        return run_state.numbers_of(notice.detail)
    together = together_of(notice)
    return together[1] if together is not None else [notice.item_id]


def stale_reason(notice: Notice, rows: Mapping[int, Item], *, still_held: Collection[int] | None = None) -> str | None:
    """Why `notice` is not worth sending any more, None to send it. `rows` holds the rows of `rows_of(notice)` that are still there; `still_held`,
    for a `run_blocked`, the rows it names that its row still holds back."""
    if notice.kind is NoticeKind.RUN_BLOCKED:
        blocker = rows.get(notice.item_id)
        if blocker is None or blocker.state in CLOSED_STATES:
            return "row_closed"
        return "rows_moved" if still_held is not None and not still_held else None
    if notice.kind in _STARTS_ROWS or together_of(notice) is not None:
        named = [rows.get(number) for number in rows_of(notice)]
        return "row_closed" if named and all(row is None or row.state in CLOSED_STATES for row in named) else None
    if notice.kind not in _ASKS_FOR_WORK:
        return None
    item = rows.get(notice.item_id)
    if item is None:
        return "row_gone"
    if item.state in CLOSED_STATES:
        return "row_closed"
    if notice.kind is NoticeKind.ASSIGNED and item.assignee != notice.to:
        return "given_to_another"
    if notice.kind is NoticeKind.NEXT_CHECK and (item.state is not State.WAITING or item.next_check != notice.detail):
        return "day_moved"
    if notice.kind is NoticeKind.RECHECK and recheck_day(item) != notice.detail:
        return "day_moved"
    return None
