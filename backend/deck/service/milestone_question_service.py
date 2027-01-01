"""Deck's own question on a milestone: put it when the projects tied to the milestone are all closed and the milestone holds its proof, take it back when one opens again or the proof is emptied (`rules/milestone_question.py`).
Written in the caller's transaction, by Deck's own writer, with a line of the record each time. Called by `service/item_service.py` (a project moved, a proof was written), by
`service/link_service.py` (a milestone line made or cut) and by `service/check_service.py` (the look every ten minutes, which also reaches a book that was already in this shape).
"""
from __future__ import annotations

import sqlite3

from backend.deck.question import Question
from backend.deck.rules.milestone_question import ASKED_BY, CANDIDATES, question_title, should_ask, should_take_back
from backend.deck.store import event_log, item_rows, link_rows, question_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import EventKind, Level
from backend.deck.writer import CHECK_WRITER


def refresh_within(connection: sqlite3.Connection, now: str) -> list[int]:
    """Put the question on each open milestone that is to be asked about and take it back from each whose question no longer holds, inside a transaction the caller holds.
    → the numbers of the milestones that changed."""
    items = item_rows.list_all(connection)
    links = link_rows.list_all(connection)
    lasts = question_rows.last_by_item(connection)
    state_times = event_log.state_times(connection)
    changed: list[int] = []
    for milestone in items:
        if milestone.level is not Level.MILESTONE or milestone.id is None:
            continue
        last = lasts.get(milestone.id)
        if should_take_back(milestone, last, items, links):
            question_rows.remove(connection, last.id or 0)
            event_log.append(connection, milestone.id, now, CHECK_WRITER, EventKind.FIELDS_CHANGED, {"question": {"from": last.title, "to": None}})
            changed.append(milestone.id)
        elif should_ask(milestone, last, items, links, state_times, is_proof_newer=_is_proof_newer(connection, milestone.id)):
            title = question_title(milestone)
            question_rows.add(connection, Question(item_id=milestone.id, title=title, candidates=CANDIDATES, asked_by=ASKED_BY, asked_at=now))
            event_log.append(connection, milestone.id, now, CHECK_WRITER, EventKind.FIELDS_CHANGED, {"question": {"from": None, "to": title}})
            changed.append(milestone.id)
    return changed


def _is_proof_newer(connection: sqlite3.Connection, milestone_id: int) -> bool:
    """Whether the record of the milestone has its proof written after its last answer. The order of the lines says it: two writes of one second have the same time."""
    last = next((event.kind for event in reversed(event_log.read(connection, milestone_id)) if event.kind in (EventKind.EVIDENCE_CHANGED, EventKind.ANSWERED)), None)
    return last is EventKind.EVIDENCE_CHANGED


def refresh(database: DeckDatabase, *, at: str | None = None) -> list[int]:
    """`refresh_within` in a transaction of its own. → the numbers of the milestones that changed."""
    now = database.stamp(at)
    with database.transaction() as connection:
        return refresh_within(connection, now)
