"""The queue of messages kept for a tab (`SessionDef.kept_messages` with its `kept_senders` and `kept_times`), read and
changed in one place so that the three lists stay in step: what is kept, who sent it and when it was kept.

Judgement only on the tab's definition, nothing is saved here: the callers save after they change the queue.

Used by `hold_mail.py` (keeping), `hold_resume.py` (handing over) and `accounts/account_move.py` (words carried over from a
claude that was stopped).
"""
from __future__ import annotations

from backend._common.state import SessionDef

#: The sender of a text taken from the queue of a claude that was stopped to move its tab. Such a text goes after the
#: message to carry on, and is not given up: nobody else has it.
CARRIED = "carried"


def _match_lengths(meta: SessionDef, now: float) -> None:
    """Make `kept_senders` and `kept_times` as long as `kept_messages` (a queue written by an older version, or set
    by hand, may have none)."""
    count = len(meta.kept_messages)
    meta.kept_senders[:] = (meta.kept_senders + [None] * count)[:count]
    meta.kept_times[:] = (meta.kept_times + [now] * count)[:count]


def append(meta: SessionDef, text: str, sender: str | None, now: float) -> None:
    """Put `text` (a message in its envelope) after the ones kept before it, with its sender (None for the client's
    own notice) and the time it is kept."""
    _match_lengths(meta, now)
    meta.kept_messages.append(text)
    meta.kept_senders.append(sender)
    meta.kept_times.append(now)


def insert_carried(meta: SessionDef, texts: list[str], at: int, now: float) -> None:
    """Put the carried-over `texts` at the place `at` of the queue: ahead of what was kept, since they were given
    first."""
    _match_lengths(meta, now)
    meta.kept_messages[at:at] = texts
    meta.kept_senders[at:at] = [CARRIED] * len(texts)
    meta.kept_times[at:at] = [now] * len(texts)


def carried_count(meta: SessionDef) -> int:
    """How many carried-over texts stand first in the queue."""
    senders = meta.kept_senders
    return next((place for place, sender in enumerate(senders) if sender != CARRIED), len(senders))


def remove_carried(meta: SessionDef, at: int, count: int) -> None:
    """Take `count` texts off the queue again from the place `at` (`insert_carried` of a move that did not happen)."""
    for queue in (meta.kept_messages, meta.kept_senders, meta.kept_times):
        del queue[at:at + count]


def head_sender(meta: SessionDef) -> str | None:
    """The sender of the first kept message, None when it has none or the queue is empty."""
    return meta.kept_senders[0] if meta.kept_senders else None


def head_kept_at(meta: SessionDef, now: float) -> float:
    """When the first kept message was kept (`now` when that was not written down)."""
    return meta.kept_times[0] if meta.kept_times else now


def pop_head(meta: SessionDef, now: float) -> None:
    """Take the first kept message off the queue, with what goes with it, and the mark of its typing."""
    _match_lengths(meta, now)
    for queue in (meta.kept_messages, meta.kept_senders, meta.kept_times):
        if queue:
            queue.pop(0)
    meta.kept_head_typed = None
