"""Builds, for the samples and the checks, the standing rows the books made before Deck stopped making them hold: the goal for the
one-off errands, the tab's project and, under it, the task "waiting on a decision" (each found again by its key). Nothing at run time
calls it: a row is made with a real parent, or with none. The goal is made `provisional`. A decision that has no task of its own is a
task under the tab's project that waits on the operator with it. Used by `sample/sample_deck.py`, `sample/real_shape_books.py` and the tests.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backend.deck.item import Item
from backend.deck.rules import permanent_names as names
from backend.deck.sample.task_estimates import UNNAMED_ESTIMATES
from backend.deck.service.item_insert import checked_insert, insert_with_record
from backend.deck.store import item_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import OPERATOR, Level, State
from backend.deck.writer import Writer


DAILY_GOAL_TITLE = "単発の用事"
TAB_PROJECT_TITLE = "単発の用事と判断待ち"
TAB_PROJECT_DELIVERABLE = f"{TAB_PROJECT_TITLE}の記録 (Deck)"
WAITING_TASK_TITLE = "判断待ち"
STANDING_DONE_CONDITION = "常設 (閉じない)"
STANDING_PURPOSE = "どの目標にも入らない用事を受ける"
GOAL_ACHIEVED_STATE = "常設 (期日を持たない)"


@dataclass(frozen=True, slots=True)
class StandingRows:
    goal_id: int
    project_id: int
    waiting_task_id: int


def ensure_standing_rows(database: DeckDatabase, writer: Writer, *, tab_name: str, tier_id: str, at: str | None = None) -> StandingRows:
    """The standing rows of the tab `tab_name` (whose tier id is `tier_id`), made where they are missing."""
    now = database.stamp(at)
    with database.transaction() as connection:
        return _ensure(connection, now, writer, tab_name, tier_id)


def add_decision_without_parent(database: DeckDatabase, writer: Writer, *, tab_name: str, tier_id: str, item: Item,
                                at: str | None = None) -> Item:
    """Put a decision that has no task of its own: a task under the tab's project that waits on the operator with it, held by the tier unless it
    names another assignee. `item` must hold what such a question needs (its title, which is the question, a due date, a recommendation,
    candidates). Raises `Refused` when it does not."""
    now = database.stamp(at)
    with database.transaction() as connection:
        standing = _ensure(connection, now, writer, tab_name, tier_id)
        unnamed = {name: value for name, value in UNNAMED_ESTIMATES.items() if getattr(item, name) is None}
        asking = item.with_changes(level=Level.TASK, parent_id=standing.project_id, assignee=item.assignee or tier_id, state=State.WAITING,
                                   waiting_on=OPERATOR, wait_condition=item.title, question_due=item.due, **unnamed)
        return checked_insert(connection, now, writer, asking)


def _ensure(connection: sqlite3.Connection, now: str, writer: Writer, tab_name: str, tier_id: str) -> StandingRows:
    goal = _find_or_make(connection, now, writer, Item(
        level=Level.GOAL, title=DAILY_GOAL_TITLE, done_condition=GOAL_ACHIEVED_STATE, state=State.PROVISIONAL,
        permanent_key=names.DAILY_GOAL_KEY))
    project = _find_or_make(connection, now, writer, Item(
        level=Level.PROJECT, parent_id=goal.id, title=TAB_PROJECT_TITLE, owner=tier_id,
        deliverable=TAB_PROJECT_DELIVERABLE, done_condition=STANDING_DONE_CONDITION,
        purpose=STANDING_PURPOSE, permanent_key=names.tab_project_key(tab_name)))
    task = _find_or_make(connection, now, writer, Item(
        level=Level.TASK, parent_id=project.id, title=WAITING_TASK_TITLE, assignee=tier_id,
        done_condition=STANDING_DONE_CONDITION, state=State.DOING, permanent_key=names.waiting_task_key(tab_name)))
    return StandingRows(goal.id or 0, project.id or 0, task.id or 0)


def _find_or_make(connection: sqlite3.Connection, now: str, writer: Writer, item: Item) -> Item:
    found = item_rows.find_by_permanent_key(connection, item.permanent_key or "")
    if found is not None:
        return found
    return checked_insert(connection, now, writer, item, standing=True)
