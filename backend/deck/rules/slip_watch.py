"""What the watch for a stall tells, judged from what it reads now and what it kept: that the expected end of "Running" has moved half a day later
with no row added to explain it, and that a pull request with green checks has not gone in for an hour. Pure: the books, the list of pull requests and
the time are handed in. Used by `doors/slip_watch_door.py`; the words are `rules/slip_watch_text.py`'s and the memory is kept by
`store/slip_watch_store.py`.
"""
from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from backend.deck.rules.dates import parse_time
from backend.deck.rules.finish_time import MS_PER_HOUR, Reading, read_running

# How much later than it stood the expected end has to be, and how much later again for another thing it hangs on.
SLIP_LINE_MS = 12 * MS_PER_HOUR
# How long a pull request stands green before it is told of.
GREEN_LINE = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class FinishMemory:
    """What is kept between two looks at the expected end. `at_ms` is the end as it stood at the last look that gave one; `open`, `read` and `spent`
    are the rows counted at the last look and how long they had been worked on (`finish_time.Reading`). `slip_ms` is how much later it has become since the line it is counted from. `told_ms` is the slip at the last notice (0 before
    one) and `told` what the notices since that line hung on."""

    at_ms: float | None
    open: frozenset[str]
    read: frozenset[str]
    slip_ms: float = 0
    told_ms: float = 0
    told: frozenset[str] = frozenset()
    spent: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Slip:
    """An end that moved from `from_ms` to `to_ms`, and what it hangs on (`finish_time.Finish.leading`)."""

    from_ms: float
    to_ms: float
    leading: str


@dataclass(frozen=True, slots=True)
class Pull:
    repo: str
    number: int
    url: str
    green_since: datetime

    @property
    def key(self) -> tuple[str, int]:
        return (self.repo, self.number)


def look_at_finish(books: Sequence[Mapping[str, Any]], now_ms: float, memory: FinishMemory | None) -> tuple[FinishMemory | None, Slip | None]:
    """One look at the expected end. → what to keep (None when no row of "Running" is open, so that the next one is counted anew), and the slip to
    tell of, None for nothing. Only the rows counted at the last look are compared, so that the work added since, or back from waiting for the
    operator, is no slip."""
    held = {} if memory is None else memory.spent
    now = read_running(books, now_ms, held=held)
    if now.finish is None:
        return None, None
    at_ms = now.finish.at_ms
    if memory is None or memory.at_ms is None:
        return FinishMemory(at_ms, now.open, now.read, spent=now.spent), None
    then = read_running(books, now_ms, only=Reading(None, memory.open, memory.read), held=held).finish
    slip = None
    kept = memory
    if then is not None and then.at_ms is not None:
        moved = memory.slip_ms + then.at_ms - memory.at_ms
        if moved <= 0:
            kept = replace(memory, slip_ms=0, told_ms=0, told=frozenset())
        else:
            kept = replace(memory, slip_ms=moved)
            if moved - memory.told_ms >= SLIP_LINE_MS and then.leading not in memory.told:
                slip = Slip(then.at_ms - moved, then.at_ms, then.leading)
                kept = replace(kept, told_ms=moved, told=memory.told | {then.leading})
    # a look that counts no row gives no time: the last one is kept, and with no row to compare, the next look moves nothing
    return replace(kept, at_ms=memory.at_ms if at_ms is None else at_ms, open=now.open, read=now.read, spent=now.spent), slip


def parse_pulls(text: str) -> list[Pull] | None:
    """The pull requests the command printed, None when it is not a list of `{repo, number, url, green_since}` of one line each."""
    try:
        listed = json.loads(text)
    except ValueError:
        return None
    if not isinstance(listed, list):
        return None
    pulls = [_pull_of(one) for one in listed]
    return None if any(pull is None for pull in pulls) else pulls


def _pull_of(one: object) -> Pull | None:
    if not isinstance(one, dict):
        return None
    repo, number, url, since = (one.get(name) for name in ("repo", "number", "url", "green_since"))
    # both go into a message typed into a tab: a word with a space or a line break in it could pass for more of the message
    if not all(isinstance(word, str) and word and word.isprintable() and " " not in word for word in (repo, url)):
        return None
    if not isinstance(number, int) or isinstance(number, bool) or not url.startswith(("https://", "http://")):
        return None
    moment = parse_time(since) if isinstance(since, str) else None
    return None if moment is None else Pull(repo, number, url, moment)


def look_at_pulls(pulls: Sequence[Pull], now: datetime, told: Collection[tuple[str, int]]) -> tuple[list[tuple[str, int]], list[Pull]]:
    """One look at the green pull requests. → the ones to keep as told (one no longer listed is forgotten), and the ones to tell of now."""
    due: dict[tuple[str, int], Pull] = {}
    for pull in pulls:
        if pull.key not in told and now - pull.green_since >= GREEN_LINE:
            due[pull.key] = pull
    listed = {pull.key for pull in pulls}
    return sorted({*(key for key in told if key in listed), *due}), list(due.values())
