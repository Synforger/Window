"""How many child tabs are working on a task now: the child tabs at work at this moment that were opened for the row (the rows
a child tab keeps, `<book>#<number>`) or took it up themselves (the `started` lines of its record), each counted once. A task
is held by a tier, never by a child tab, so this count is all that shows the children. A child tab that keeps no rows and took
none up is counted on none. Pure: whether a conversation is a working child tab, and which rows each tab keeps, are given by
the caller. Used by `service/read_service.py`.
"""
from __future__ import annotations

from typing import Callable, Iterable, Mapping, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.vocabulary import CLOSED_STATES, EventKind, Level


def working_children(items: Sequence[Item], events: Iterable[Event], is_working_child: Callable[[str], bool],
                     rows_of_tabs: Mapping[str, Sequence[str]], book: str) -> dict[int, int]:
    """For each open task of the book `book` with at least one, the number of different working children that were opened for
    it (`rows_of_tabs`: the rows each tab was opened for) or took it up."""
    open_tasks = {item.id for item in items if item.level is Level.TASK and item.state not in CLOSED_STATES}
    sessions: dict[int, set[str]] = {}
    for event in events:
        session_id = event.payload.get("session_id")
        if event.kind is EventKind.STARTED and event.item_id in open_tasks and isinstance(session_id, str):
            sessions.setdefault(event.item_id, set()).add(session_id)
    written = {f"{book}#{item_id}": item_id for item_id in open_tasks}
    for tab_id, rows in rows_of_tabs.items():
        for row in rows:
            if row in written:
                sessions.setdefault(written[row], set()).add(tab_id)
    counts = {item_id: sum(1 for session_id in ids if is_working_child(session_id)) for item_id, ids in sessions.items()}
    return {item_id: count for item_id, count in counts.items() if count > 0}
