"""The hours of a task as a write of it and the day's look have them (`rules/estimate_hours.py`): the hours a tab gives are kept as what it
read (`estimate_read`) and the row takes them corrected by how far the done tasks were off. With `estimate_why` the given hours stand;
the operator's stand and are never moved. Once a day in Japan every open task that holds a corrected value is corrected again from what
it was read at, never from the value itself. Used by `service/item_insert.py`, `service/item_service.py` and `doors/estimate_refresh_door.py`.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from backend.deck.item import ESTIMATE_FIELDS, Item
from backend.deck.rules.dates import parse_time
from backend.deck.rules.estimate_hours import SOURCE_OPERATOR, SOURCE_RECORDS, SOURCE_TAB, Corrected, DoneHours, corrected
from backend.deck.rules.estimate_rollup import rolled_up
from backend.deck.rules.spent_part import japan_day
from backend.deck.store import event_log, item_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import CLOSED_STATES, EventKind, Level, WriterKind
from backend.deck.writer import CHECK_WRITER, Writer

AUTO_RECORDS = "records"


def takes_read(item: Item) -> bool:
    return item.level is Level.TASK and item.permanent_key is None and item.source_name is None and not item.is_operators_task


def for_new_row(connection: sqlite3.Connection, now: str, writer: Writer, item: Item) -> Item:
    if writer.is_human:
        return item.with_changes(estimate_source=SOURCE_OPERATOR if item.estimate_hours is not None else None, estimate_why=None)
    if not takes_read(item) or item.estimate_hours is None:
        return item
    return item.with_changes(**_read(now, done_hours(connection), item, item.estimate_hours, item.estimate_why))


def for_write(connection: sqlite3.Connection, now: str, writer: Writer, before: Item, values: dict[str, Any], *,
              by_decision: bool = False) -> dict[str, Any]:
    """The fields a write of `before` puts, with what it means for the hours. `by_decision` is a write the operator decided."""
    if "estimate_hours" not in values:
        return values
    hours = values["estimate_hours"]
    if writer.is_human or by_decision:
        if hours == before.estimate_hours:
            return values
        return {**values, "estimate_source": SOURCE_OPERATOR, "estimate_why": None, "estimate_read": None, "estimate_basis": None}
    after = before.with_changes(**values)
    why = (values.get("estimate_why") or "").strip()
    # the corrected value sent back is no new read: reading it would correct it twice
    if hours is None or not takes_read(after) or (not why and hours == before.estimate_hours):
        return values
    return {**values, **_read(now, done_hours(connection), after, hours, why)}


def done_hours(connection: sqlite3.Connection) -> list[DoneHours]:
    """The done tasks a factor is taken from, oldest first. A row from before the read was kept is read at its own estimate, unless that
    was copied from its actual (the head's two the same) or written by the operator."""
    found = []
    for row in item_rows.done_tasks(connection):
        if row.source == SOURCE_OPERATOR or (row.source is None and row.wrote == WriterKind.HUMAN.value):
            continue
        if row.read_json is not None:
            read = json.loads(row.read_json).get("hours")
        else:
            copied = row.head_estimate is not None and row.head_estimate == row.head_actual
            read = None if copied else row.estimate_hours
        if read is None or read <= 0:
            continue
        found.append(DoneHours((row.children_estimate or 0) > 0, read, row.actual_hours,
                               _seconds(row.created_at, row.done_at), row.done_at))
    return sorted(found, key=lambda task: task.done_at)


def refresh(database: DeckDatabase) -> int:
    """Once a day in Japan, correct the hours of every open task again from what it was read at, and sort the rows from before the
    source was kept. No line of the record but the one that sorts a tab's row, and no new `updated_at`. → how many rows were written."""
    now = database.now()
    day = japan_day(parse_time(now))
    with database.reading() as connection:
        if item_rows.estimates_refreshed_on(connection) == day:
            return 0
    with database.transaction() as connection:
        if item_rows.estimates_refreshed_on(connection) == day:
            return 0
        written = _refresh_rows(connection, now)
        item_rows.note_estimates_refreshed(connection, day)
    return written


def _refresh_rows(connection: sqlite3.Connection, now: str) -> int:
    """Everything is worked out before the first write: a line of the record written on the way would make each later read of the
    record take the whole of it again."""
    items = {item.id: item for item in item_rows.list_all(connection)}
    tasks = done_hours(connection)
    summed = {item.parent_id for item in items.values() if any(getattr(item, name) is not None for name in ESTIMATE_FIELDS)}
    changed: dict[int, Item] = {}
    sorted_now: list[int] = []
    for item in items.values():
        if item.state in CLOSED_STATES or not takes_read(item) or item.id in summed:
            continue
        if item.estimate_source == SOURCE_RECORDS:
            found = _corrected(now, tasks, item, json.loads(item.estimate_read)["hours"])
            first = json.loads(item.estimate_basis or "{}").get("first", found.hours)
            after = item.with_changes(estimate_hours=found.hours, estimate_basis=_basis(found, first))
        elif item.estimate_source is None and item.estimate_hours is not None:
            wrote = next((event for event in reversed(event_log.read(connection, item.id))
                          if event.kind in (EventKind.ESTIMATE_CHANGED, EventKind.CREATED)), None)
            if wrote is not None and wrote.writer_kind is WriterKind.HUMAN:
                after = item.with_changes(estimate_source=SOURCE_OPERATOR)
            else:
                after = item.with_changes(**_read(now, tasks, item, item.estimate_hours, None))
                sorted_now.append(item.id)
        else:
            continue
        if after != item:
            changed[after.id] = after
    rows = {**items, **changed}
    for parent_id in [item.parent_id for item in changed.values()]:
        for parent in rolled_up(rows, parent_id):
            rows[parent.id] = changed[parent.id] = parent
    for after in changed.values():
        item_rows.replace(connection, after)
    for item_id in sorted_now:
        before, after = items[item_id].estimate_hours, rows[item_id].estimate_hours
        if before != after:
            event_log.append(connection, item_id, now, CHECK_WRITER, EventKind.ESTIMATE_CHANGED,
                             {"estimate_hours": {"from": before, "to": after}, "auto": AUTO_RECORDS})
    return len(changed)


def _read(now: str, tasks: list[DoneHours], item: Item, read: float, why: str | None) -> dict[str, Any]:
    """The fields of a row whose tab read it at `read` hours."""
    kept = {"estimate_read": json.dumps({"hours": read})}
    if why and why.strip():
        return {**kept, "estimate_hours": read, "estimate_source": SOURCE_TAB, "estimate_why": why.strip(), "estimate_basis": None}
    found = _corrected(now, tasks, item, read)
    return {**kept, "estimate_hours": found.hours, "estimate_source": SOURCE_RECORDS, "estimate_why": None,
            "estimate_basis": _basis(found, found.hours)}


def _corrected(now: str, tasks: list[DoneHours], item: Item, read: float) -> Corrected:
    return corrected(tasks, read, (item.estimate_children_pct or 0) > 0, _seconds(item.created_at or now, now))


def _basis(found: Corrected, first: float) -> str:
    return json.dumps({"factor": round(found.factor, 4), "count": found.count, "group": found.group, "first": first})


def _seconds(start: str, end: str) -> float:
    begun, ended = parse_time(start), parse_time(end)
    return max(0.0, (ended - begun).total_seconds()) if begun and ended else 0.0
