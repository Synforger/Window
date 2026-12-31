"""What each row says of how it came about, read from its record: the words the operator asked for it in (`asked_words`) and why it is in the run
(`started_by`). The one place both fields are made, for the screens and for `tabs deck show`. Reads only. Used by `doors/book_reader.py`,
`doors/your_turn.py` and `doors/notice_sender.py`.
"""
from __future__ import annotations

from typing import Any, Collection, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.rules import run_reason, run_state
from backend.deck.rules.approval_line import asked_words
from backend.deck.store import event_log
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import State


def origins(database: DeckDatabase, items: Sequence[Item], *, titled: Sequence[Item] | None = None) -> dict[int, dict[str, Any]]:
    """`{asked_words, started_by}` of each row of `items` (rows of one book), by number. Each is None when there is nothing to say: no words the
    backend read, and a row that is not in the run. `titled` are the rows whose titles name the row another is needed by (`items` when left out):
    a caller that asks only for the rows it shows gives every row of the book."""
    records = _records(database, [item.id or 0 for item in items])
    titles = {item.id: item.title for item in (items if titled is None else titled)}
    found: dict[int, dict[str, Any]] = {}
    for item in items:
        record = records.get(item.id or 0, [])
        words = asked_words(record)
        run_at = item.run_at if item.state not in (State.CANCELLED, State.SOMEDAY) else None
        found[item.id or 0] = {
            "asked_words": run_reason.shown_words(words.text) if words is not None else None,
            "started_by": run_reason.shown_reason(run_state.reason_of_run(record), run_at, titles.get) if run_at is not None else None,
        }
    return found


def forms_of_runs(database: DeckDatabase, item_ids: Collection[int]) -> dict[int, str]:
    """The form of the reason (`rules/run_reason.py`) each of the rows `item_ids` went into the run with, by number."""
    records = _records(database, item_ids)
    return {item_id: run_reason.form_of(run_state.reason_of_run(records.get(item_id, []))) for item_id in item_ids}


def _records(database: DeckDatabase, item_ids: Collection[int]) -> dict[int, list[Event]]:
    """The lines of the rows `item_ids` that say who asked for a row or put it into the run, by row, each oldest first."""
    found: dict[int, list[Event]] = {}
    with database.reading() as connection:
        for event in event_log.read_origin_lines(connection, item_ids):
            found.setdefault(event.item_id, []).append(event)
    return found
