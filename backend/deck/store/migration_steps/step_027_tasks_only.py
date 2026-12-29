"""Step 27 of the tables: a row is a task, and the request (level `subtask`) and the review (state `review`) are gone. It adds two columns of
`items`: `no_depends` (the writer of a row declared that nothing is needed first) and `run_at` (when the operator set the row running), and moves
what was written under the old words. Every request, closed and hidden ones too, becomes a task beside the task it was under (the same parent),
keeping its number, assignee, state and record. That task is tied to it by a line: `depends` when the task is waiting and the request still open
(and the line would close no loop), else `related`; a `depends` line already there is kept and no other is added. A request done with no proof is
given one line saying so (a done task needs a proof to be written again). An estimate the task held as the sum of its requests' is emptied, so
that the sum above them stays what it was and nothing is counted twice. A row in `review`, and a proposal that kept `review` as the state to go
back to, are at work (`doing`). Running it again changes nothing. The columns of a review stay as they were written and are not read.
Listed in `store/migration_list.py`.
"""
from __future__ import annotations

import json
import sqlite3

from backend.deck.store.migrations import Migration, MigrationInputs

COLUMNS = {"no_depends": "INTEGER NOT NULL DEFAULT 0", "run_at": "TEXT"}
# The words of the old form, which no other code holds any more.
_REQUEST_LEVEL = "subtask"
_REVIEW_STATE = "review"
_BACK_TO = "back_to"
# What a request that was done with no proof is given as its proof.
NO_PROOF_LINE = "移行の時に証拠が無かった"
_ESTIMATES = ("estimate_head_pct", "estimate_children_pct", "estimate_hours")


def _run(connection: sqlite3.Connection, inputs: MigrationInputs) -> None:
    _add_columns(connection)
    _move_requests(connection)
    connection.execute("UPDATE items SET state = 'doing' WHERE state = ?", (_REVIEW_STATE,))
    _move_kept_states(connection)


def _add_columns(connection: sqlite3.Connection) -> None:
    present = {row[1] for row in connection.execute("PRAGMA table_info(items)")}
    for name, kind in COLUMNS.items():
        if name not in present:
            connection.execute(f"ALTER TABLE items ADD COLUMN {name} {kind}")


def _move_requests(connection: sqlite3.Connection) -> None:
    requests = connection.execute(
        f"SELECT id, parent_id, state, done_evidence, created_at, {', '.join(_ESTIMATES)} FROM items WHERE level = ? ORDER BY id", (_REQUEST_LEVEL,)
    ).fetchall()
    estimated: set[int] = set()
    for request in requests:
        item_id, task_id, state, evidence, made_at = request[0], request[1], request[2], request[3], request[4]
        task = connection.execute("SELECT parent_id, state FROM items WHERE id = ?", (task_id,)).fetchone() if task_id is not None else None
        parent_id = task[0] if task is not None else None
        position = connection.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM items WHERE parent_id IS ?", (parent_id,)).fetchone()[0]
        connection.execute("UPDATE items SET level = 'task', parent_id = ?, position = ? WHERE id = ?", (parent_id, position, item_id))
        if task is None:
            continue
        _tie(connection, task_id, task[1], item_id, state, made_at)
        if any(value is not None for value in request[5:]):
            estimated.add(task_id)
        if state == "done" and not (evidence or "").strip():
            connection.execute("UPDATE items SET done_evidence = ? WHERE id = ?", (NO_PROOF_LINE, item_id))
    for task_id in sorted(estimated):
        connection.execute(f"UPDATE items SET {', '.join(f'{name} = NULL' for name in _ESTIMATES)} WHERE id = ?", (task_id,))


def _tie(connection: sqlite3.Connection, task_id: int, task_state: str, request_id: int, request_state: str, made_at: str) -> None:
    """Draw the line from the task to the row that was its request, unless a `depends` line already joins them either way."""
    joined = connection.execute(
        "SELECT kind FROM links WHERE (item_id = ? AND other_id = ?) OR (item_id = ? AND other_id = ?)",
        (task_id, request_id, request_id, task_id)).fetchall()
    kinds = {row[0] for row in joined}
    if "depends" in kinds:
        return
    waits = task_state == "waiting" and request_state not in ("done", "cancelled") and not _needs(connection, request_id, task_id)
    kind = "depends" if waits else "related"
    if kind not in kinds:
        connection.execute("INSERT INTO links (kind, item_id, other_id, external_db, created_at) VALUES (?, ?, ?, NULL, ?)",
                           (kind, task_id, request_id, made_at))


def _needs(connection: sqlite3.Connection, item_id: int, other_id: int) -> bool:
    """Whether the row `item_id` needs `other_id` first, directly or through others."""
    seen: set[int] = set()
    pending = [item_id]
    while pending:
        current = pending.pop()
        if current == other_id:
            return True
        if current in seen:
            continue
        seen.add(current)
        pending.extend(row[0] for row in connection.execute(
            "SELECT other_id FROM links WHERE kind = 'depends' AND item_id = ? AND other_id IS NOT NULL", (current,)))
    return False


def _move_kept_states(connection: sqlite3.Connection) -> None:
    """A proposal that keeps the state a row goes back to keeps `doing` for `review`."""
    for entry_id, text in connection.execute("SELECT id, changes FROM proposal_entries").fetchall():
        changes = json.loads(text or "{}")
        if changes.get(_BACK_TO) == _REVIEW_STATE:
            changes[_BACK_TO] = "doing"
            connection.execute("UPDATE proposal_entries SET changes = ? WHERE id = ?", (json.dumps(changes, ensure_ascii=False), entry_id))


STEP = Migration(version=27, name="tasks_only", run=_run)
