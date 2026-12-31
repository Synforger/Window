"""When the patrol tries an owed notice again, and which owed notices go to a tab as one message. Pure. Used by `doors/notice_sender.py`."""
from __future__ import annotations

from datetime import datetime, timedelta

from backend.deck.notice import Notice
from backend.deck.pending_notice import PendingNotice
from backend.deck.rules import run_state
from backend.deck.rules.dates import parse_time
from backend.deck.vocabulary import NoticeKind

# How long a notice waits after its first, second, third refusal, and after every later one. It never grows past the last, so that what the
# operator settled is not held back long once what made the other side refuse is mended.
RETRY_WAITS = (timedelta(minutes=10), timedelta(minutes=20), timedelta(minutes=40), timedelta(hours=1))

# What only tells its reader something: what the operator settled and the orders of a run each stay a message of their own.
_JOINABLE_KINDS = frozenset({NoticeKind.ASSIGNED, NoticeKind.UNBLOCKED, NoticeKind.NEXT_CHECK, NoticeKind.DUE_FOLLOW, NoticeKind.RECHECK,
                             NoticeKind.OFF_RULE, NoticeKind.DIGEST})


def is_due(pending: PendingNotice, now: datetime) -> bool:
    """Whether the patrol tries `pending` at `now`: always for one that was never refused, else once its wait since the last refusal is over."""
    last = parse_time(pending.last_attempt_at)
    if pending.attempts <= 0 or last is None:
        return True
    return now - last >= RETRY_WAITS[min(pending.attempts, len(RETRY_WAITS)) - 1]


def is_joinable(notice: Notice) -> bool:
    """Whether `notice` may share a message with others for the same tab (not one that tells its reader to start a row)."""
    return notice.kind in _JOINABLE_KINDS and not run_state.has_start_mark(notice)


def age_order(pending: PendingNotice) -> tuple[float, int]:
    """The key that sorts owed notices of several books oldest first."""
    kept = parse_time(pending.created_at)
    return (kept.timestamp() if kept is not None else 0.0, pending.id)
