"""The news that a row the operator asked for is done: a row the record says they asked for (`approval_line.was_asked_by_operator`; the text a tab wrote in `request_text` alone does not say so) or that is in the run (`run_at`: pressed on the screen, or put in by a tab for a request of theirs), is not the operator's own, and was
moved to done by someone else. It stays among what the operator looks at for `DONE_NEWS_DAYS` days after it was done, until they mark it seen (a line of kind
`reviewed` that names the line that closed it, as for the changes a tab made on its own: `rules/review_lines.py`). Pure over the rows and their record.
Used by `service/review_service.py` and `doors/your_turn.py`.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Collection, Iterable, Mapping, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.rules.approval_line import was_asked_by_operator
from backend.deck.rules.dates import parse_time
from backend.deck.vocabulary import OPERATOR, EventKind, State, WriterKind

# How long the news of a row done stays after it was done, when the operator does not mark it seen.
DONE_NEWS_DAYS = 14


def is_done_by_others(item: Item) -> bool:
    """Whether `item` is done and not the operator's own to do."""
    return item.state is State.DONE and item.assignee != OPERATOR


def is_asked_for_and_done(item: Item, record: Sequence[Event]) -> bool:
    """Whether `item` is a row the operator asked for (`record` says so, or it is in the run) that is done and not their own to do."""
    return is_done_by_others(item) and (item.run_at is not None or was_asked_by_operator(record))


def closing_line(events: Sequence[Event]) -> Event | None:
    """The last line of a row's record that moved it to done, written by someone other than the operator; None when there is none."""
    moves = [event for event in events if event.kind is EventKind.STATE_CHANGED and event.payload.get("to") == State.DONE.value]
    last = max(moves, key=lambda event: (event.at, event.id), default=None)
    return None if last is None or last.writer_kind is WriterKind.HUMAN else last


def seen_lines(reviews: Iterable[Event]) -> frozenset[int]:
    """The numbers of the lines the operator marked seen (`reviewed` lines name them by `event_id`)."""
    return frozenset(line.payload.get("event_id") for line in reviews if line.kind is EventKind.REVIEWED)


def news_line(record: Sequence[Event], seen: Collection[int], now: datetime) -> Event | None:
    """The closing line of `record` when it is still news: not marked seen, and `DONE_NEWS_DAYS` not yet passed; None otherwise."""
    line = closing_line(record)
    stamp = parse_time(line.at) if line is not None else None
    if line is None or line.id in seen or stamp is None or now - stamp >= timedelta(days=DONE_NEWS_DAYS):
        return None
    return line


def done_news(items: Iterable[Item], events_by_item: Mapping[int, Sequence[Event]], seen: Collection[int], now: datetime) -> list[Event]:
    """The lines that closed the rows `items` the operator asked for and has not marked seen, newest first, for `DONE_NEWS_DAYS` days after the close.
    `events_by_item` holds of each row its closing moves and the lines that say who asked for it."""
    found: list[Event] = []
    for item in items:
        record = events_by_item.get(item.id or 0, ())
        if not is_asked_for_and_done(item, record):
            continue
        if (line := news_line(record, seen, now)) is not None:
            found.append(line)
    return sorted(found, key=lambda line: (line.at, line.id), reverse=True)
