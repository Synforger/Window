"""Rows of `items` as `Item` values: read one or all, add one, replace one, move positions. A row's question fields (`recommendation`, `answer` and the
rest) are not kept in the table of rows: a row read shows the last question put on it (`store/question_rows.py`), and a row written keeps its question
there and leaves those columns empty. Reads and writes the tables only; judging whether a write is allowed is `rules/`, deciding to write is `service/`.
The lists leave out a hidden row (one with `hidden_at`); a row read by its number or its key is found hidden or not. Used by `service/`.
"""
from __future__ import annotations

import json
import sqlite3
import weakref
from dataclasses import dataclass
from typing import Any, Collection, Sequence

from backend.deck.item import FIELD_NAMES, Item
from backend.deck.question import Question
from backend.deck.rules.party_form import IDENTITY, PartyForm
from backend.deck.rules.question_of_item import QUESTION_FIELDS, shown_in_row
from backend.deck.store import question_rows
from backend.deck.store.deck_database import BookConnection, kept_of, made_of, parties_of
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, Health, Level, State, WriterKind

_COLUMNS = ", ".join(FIELD_NAMES)
_WRITTEN = [name for name in FIELD_NAMES if name != "id"]
# From this many rows the questions of all rows are read in one go: it is cheaper than naming the rows.
_READ_ALL_FROM = 200
#: The fields that hold a tier id: written in the form of the book (`PartyForm`).
TIER_FIELDS = ("owner", "assignee")


def to_item(row: sqlite3.Row, parties: PartyForm = IDENTITY, question: Question | None = None) -> Item:
    """The row as a value, with the question fields of `question` (the last put on it) in place of the table's empty ones."""
    values: dict[str, Any] = {name: row[name] for name in FIELD_NAMES}
    values.update(shown_in_row(question))
    for name in TIER_FIELDS:
        values[name] = parties.read(values[name])
    values["level"] = Level(values["level"])
    values["state"] = State(values["state"])
    values["health"] = Health(values["health"]) if values["health"] is not None else None
    values["needs_human"] = bool(values["needs_human"])
    values["no_depends"] = bool(values["no_depends"])
    values["look_at"] = tuple(json.loads(values["look_at"]))
    return Item(**values)


def _parameters(item: Item, parties: PartyForm) -> dict[str, Any]:
    values: dict[str, Any] = {name: getattr(item, name) for name in FIELD_NAMES}
    for name in TIER_FIELDS:
        values[name] = parties.written(values[name])
    for name in ("level", "state", "health"):
        values[name] = values[name].value if values[name] is not None else None
    values["needs_human"] = int(item.needs_human)
    values["no_depends"] = int(item.no_depends)
    values["look_at"] = json.dumps(list(item.look_at), ensure_ascii=False)
    values.update(candidates="[]", outcomes="[]", **{name: None for name in QUESTION_FIELDS if name not in ("candidates", "outcomes")})
    return values


def _items(connection: sqlite3.Connection, rows: Sequence[sqlite3.Row]) -> list[Item]:
    """The rows read as values, each with the last question put on it. The questions of every row are read at once when the whole book is read,
    else the ones of the rows given. A row of a book that reads as it did when its value was made is given that value again: making the
    value costs many times the read, and a write leaves all rows but a few as they were."""
    parties = parties_of(connection)
    questions = question_rows.last_by_item(connection, None if len(rows) > _READ_ALL_FROM else [row["id"] for row in rows])
    made = made_of(connection)
    if made is None:
        return [to_item(row, parties, questions.get(row["id"])) for row in rows]
    found: list[Item] = []
    for row in rows:
        source = (tuple(row), questions.get(row["id"]), parties)
        kept = made.get(row["id"])
        if kept is None or kept[0] != source:
            kept = made[row["id"]] = (source, to_item(row, parties, source[1]))
        found.append(kept[1])
    return found


def get(connection: sqlite3.Connection, item_id: int) -> Item | None:
    row = connection.execute(f"SELECT {_COLUMNS} FROM items WHERE id = ?", (item_id,)).fetchone()
    return _items(connection, [row])[0] if row is not None else None


def ancestors_of(connection: sqlite3.Connection, parent_id: int | None) -> list[Item]:
    """The row `parent_id` names and the rows above it up to the goal, nearest first; none for no parent. A row that is not there
    or a loop ends the walk."""
    found: list[Item] = []
    seen: set[int] = set()
    while parent_id is not None and parent_id not in seen:
        seen.add(parent_id)
        row = get(connection, parent_id)
        if row is None:
            break
        found.append(row)
        parent_id = row.parent_id
    return found


def _whole(connection: sqlite3.Connection, name: str, query: str, parameters: Sequence[Any] = ()) -> list[Item]:
    """A list of the whole book (`name` says which). One picture of a screen asks for these over and over, so while the book stays as
    it is each row is made into a value once and each list is read once."""
    kept = kept_of(connection)
    if kept is None:
        return _items(connection, connection.execute(query, parameters).fetchall())
    if name not in kept:
        rows = connection.execute(query, parameters).fetchall()
        made: dict[int, Item] = kept.setdefault("rows", {})
        if missing := [row for row in rows if row["id"] not in made]:
            made.update({row["id"]: item for row, item in zip(missing, _items(connection, missing))})
        kept[name] = tuple(made[row["id"]] for row in rows)
    return list(kept[name])


def list_all(connection: sqlite3.Connection) -> list[Item]:
    """Every row, by id."""
    return _whole(connection, "all", f"SELECT {_COLUMNS} FROM items WHERE hidden_at IS NULL ORDER BY id")


def list_for_waits(connection: sqlite3.Connection) -> list[Item]:
    """`list_all` with the hidden rows that are closed: a row put out of sight still says that the wait for it is over (`rules/prerequisites.py`)."""
    closed = [state.value for state in CLOSED_STATES]
    return _whole(connection, "for_waits", f"SELECT {_COLUMNS} FROM items WHERE hidden_at IS NULL OR state IN (?, ?) ORDER BY id", closed)


def list_children(connection: sqlite3.Connection, parent_id: int | None) -> list[Item]:
    """The rows under `parent_id` (the goals for `None`), in their position."""
    rows = connection.execute(
        f"SELECT {_COLUMNS} FROM items WHERE parent_id IS ? AND hidden_at IS NULL ORDER BY position, id", (parent_id,)
    )
    return _items(connection, rows.fetchall())


def open_rows_below(connection: sqlite3.Connection, item_id: int) -> list[Item]:
    """The rows under `item_id`, at any depth, that are not closed (a hidden row is not read), in the order they are found."""
    found: list[Item] = []
    seen = {item_id}
    pending = [item_id]
    while pending:
        for child in list_children(connection, pending.pop()):
            if child.id is None or child.id in seen:
                continue
            seen.add(child.id)
            pending.append(child.id)
            if child.state not in CLOSED_STATES:
                found.append(child)
    return found


def find_by_permanent_key(connection: sqlite3.Connection, key: str) -> Item | None:
    row = connection.execute(f"SELECT {_COLUMNS} FROM items WHERE permanent_key = ?", (key,)).fetchone()
    return _items(connection, [row])[0] if row is not None else None


def find_by_source(connection: sqlite3.Connection, source_name: str, source_id: str) -> Item | None:
    row = connection.execute(
        f"SELECT {_COLUMNS} FROM items WHERE source_name = ? AND source_id = ?", (source_name, source_id)
    ).fetchone()
    return _items(connection, [row])[0] if row is not None else None


def list_assigned_open(connection: sqlite3.Connection, assignee: str) -> list[Item]:
    """The rows whose assignee is `assignee` and that are neither done nor cancelled, by id."""
    rows = connection.execute(
        f"SELECT {_COLUMNS} FROM items WHERE assignee = ? AND state NOT IN (?, ?) AND hidden_at IS NULL ORDER BY id",
        (parties_of(connection).written(assignee), State.DONE.value, State.CANCELLED.value),
    )
    return _items(connection, rows.fetchall())


def list_open_tasks_under_owner(connection: sqlite3.Connection, owner: str) -> list[Item]:
    """The tasks, neither done nor cancelled, under a project whose owner is `owner`, by id."""
    columns = ", ".join(f"task.{name}" for name in FIELD_NAMES)
    rows = connection.execute(
        f"SELECT {columns} FROM items AS task JOIN items AS project ON task.parent_id = project.id "
        "WHERE project.level = ? AND project.owner = ? AND task.level = ? AND task.state NOT IN (?, ?) AND task.hidden_at IS NULL ORDER BY task.id",
        (Level.PROJECT.value, parties_of(connection).written(owner), Level.TASK.value, State.DONE.value, State.CANCELLED.value),
    )
    return _items(connection, rows.fetchall())


def next_position(connection: sqlite3.Connection, parent_id: int | None) -> int:
    row = connection.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM items WHERE parent_id IS ?", (parent_id,)).fetchone()
    return row[0]


def add(connection: sqlite3.Connection, item: Item, *, answered_by: str | None = None) -> int:
    """Add a row. → its id. The question fields it holds are kept as its question; `answered_by` is who wrote the answer among them."""
    placeholders = ", ".join(f":{name}" for name in _WRITTEN)
    cursor = connection.execute(f"INSERT INTO items ({', '.join(_WRITTEN)}) VALUES ({placeholders})", _parameters(item, parties_of(connection)))
    item_id = int(cursor.lastrowid)
    question_rows.save_item_question(connection, item.with_changes(id=item_id), answered_by=answered_by)
    return item_id


def replace(connection: sqlite3.Connection, item: Item, *, answered_by: str | None = None) -> None:
    """Write every field of the row `item.id`. The question fields go to its last question (or a new one when it asks again after an answer);
    `answered_by` is who wrote the answer this write brings."""
    assignments = ", ".join(f"{name} = :{name}" for name in _WRITTEN)
    connection.execute(f"UPDATE items SET {assignments} WHERE id = :id", _parameters(item, parties_of(connection)))
    question_rows.save_item_question(connection, item, answered_by=answered_by)


@dataclass(frozen=True, slots=True)
class DoneTaskRow:
    """One done task as it says itself: `read_json` the hours its tab read (none before that was kept), `wrote` who wrote the estimate
    of a row from before the source was kept."""

    item_id: int
    read_json: str | None
    estimate_hours: float | None
    source: str | None
    children_estimate: float | None
    head_estimate: float | None
    head_actual: float | None
    actual_hours: float | None
    created_at: str
    done_at: str
    wrote: str | None
    shares_wrote: str | None
    head_cost: float | None
    head_account: str | None
    children_cost: float | None
    children_account: str | None
    parts_json: str


# Who wrote a share of the estimate last: the row's making, or a line that changed one of the two.
SHARES_WRITTEN = """kind = 'created' OR (kind = 'estimate_changed' AND (json_extract(payload, '$.estimate_head_pct') IS NOT NULL
                   OR json_extract(payload, '$.estimate_children_pct') IS NOT NULL))"""
# Not a standing row, not a row of an outside list, not the operator's, with the hours or the head's share it took.
_DONE_TASKS = f"""
SELECT task.id, task.estimate_read, task.estimate_hours, task.estimate_source, task.estimate_children_pct, task.estimate_head_pct,
       task.actual_head_pct, task.actual_hours, task.created_at,
       COALESCE((SELECT at FROM events WHERE events.item_id = task.id AND kind = 'state_changed'
                 AND json_extract(payload, '$.to') = '{State.DONE.value}' ORDER BY id DESC LIMIT 1), task.updated_at) AS done_at,
       CASE WHEN task.estimate_source IS NULL THEN (SELECT writer_kind FROM events WHERE events.item_id = task.id
                 AND kind IN ('estimate_changed', 'created') ORDER BY id DESC LIMIT 1) END AS wrote,
       (SELECT writer_kind FROM events WHERE events.item_id = task.id AND ({SHARES_WRITTEN}) ORDER BY id DESC LIMIT 1) AS shares_wrote,
       task.estimate_head_cost_per_pct, task.estimate_head_account, task.estimate_children_cost_per_pct, task.estimate_children_account,
       (SELECT json_group_array(json_array(side, account, pct, cost_per_pct)) FROM spent_parts
        WHERE spent_parts.item_id = task.id AND pct IS NOT NULL) AS parts
FROM items AS task
WHERE task.level = '{Level.TASK.value}' AND task.state = '{State.DONE.value}' AND task.permanent_key IS NULL AND task.source_name IS NULL
      AND task.assignee IS NOT '{OPERATOR}' AND (task.actual_hours IS NOT NULL OR task.actual_head_pct IS NOT NULL)
"""
# The last line of the record, as it is: a write that is rolled back gives its numbers to the next one, which then reads differently.
_LAST_LINE = "SELECT id, item_id, at, kind, payload FROM events ORDER BY id DESC LIMIT 1"
_LINE = "SELECT id, item_id, at, kind, payload FROM events WHERE id = ?"
# The done tasks of each open book as far as they were read: (the last line of the record then, by row id).
_done_read: weakref.WeakKeyDictionary[BookConnection, tuple[tuple | None, dict[int, DoneTaskRow]]] = weakref.WeakKeyDictionary()


def done_tasks(connection: sqlite3.Connection) -> Collection[DoneTaskRow]:
    """Every done task that has hours to learn from. A book holds thousands of them and each write that asks changes none or a few, so
    they are kept and only the rows the record has a new line for are read again."""
    row = connection.execute(_LAST_LINE).fetchone()
    last = None if row is None else tuple(row)
    kept = _done_read.get(connection) if isinstance(connection, BookConnection) else None
    if kept is not None and kept[0] is not None:
        seen, found = kept
        still = connection.execute(_LINE, (seen[0],)).fetchone()
        if still is None or tuple(still) != seen:
            kept = None
        elif last != seen:
            changed = [line[0] for line in connection.execute("SELECT DISTINCT item_id FROM events WHERE id > ?", (seen[0],))]
            for item_id in changed:
                found.pop(item_id, None)
            query = f"{_DONE_TASKS} AND task.id IN (SELECT value FROM json_each(?))"
            found.update({task.item_id: task for task in _read_done(connection, query, (json.dumps(changed),))})
    if kept is None or kept[0] is None:
        found = {task.item_id: task for task in _read_done(connection, _DONE_TASKS)}
    if isinstance(connection, BookConnection):
        _done_read[connection] = (last, found)
    return found.values()


def _read_done(connection: sqlite3.Connection, query: str, parameters: Sequence[Any] = ()) -> list[DoneTaskRow]:
    return [DoneTaskRow(*row) for row in connection.execute(query, parameters)]


def estimates_refreshed_on(connection: sqlite3.Connection) -> str | None:
    """The day (`YYYY-MM-DD`) the rows not taken up last took the record; None for a book where they never did. It is the one thing kept
    in the file's `user_version` (as `YYYYMMDD`), which is this machine's own and is not carried with the tables."""
    number = connection.execute("PRAGMA user_version").fetchone()[0]
    return None if not number else f"{number // 10000:04d}-{number // 100 % 100:02d}-{number % 100:02d}"


def note_estimates_refreshed(connection: sqlite3.Connection, day: str) -> None:
    connection.execute(f"PRAGMA user_version = {int(day.replace('-', ''))}")
