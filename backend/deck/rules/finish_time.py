"""When the open rows of "Running" will be done, worked out as the screen works it out (`frontend/src/features/deck/run/finishTime.js`, with what
`runningPlan.js` counts as running, open and done), and what that time hangs on. Both sides are tried on one table of cases,
`frontend/tests/features/deck/run/finishTimeCases.json`: change one and the table tells the other. The time is the later of two readings: the longest
chain of time left along the dependencies, and the open rows at the pace rows were done in the last three hours. A row that waits for the operator or
is stuck, and every row behind one, is in neither.

The watch for a stall reads it otherwise in one thing, since a row that stopped is what it looks for: a stuck row stays in, the time it had been worked
on held at what it was while it was not stuck, and a time is given whenever a row is counted, `now` when nothing is left of their estimates.

Pure: it takes the books in the shape of `GET /deck/operator/items` and the time now. Used by `rules/slip_watch.py`.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from backend.deck.rules.dates import parse_time
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, State

MS_PER_HOUR = 3_600_000
# How far back the pace is counted.
PACE_WINDOW_MS = 3 * MS_PER_HOUR
# What the time hangs on when the pace reading is the later one. A row's key always holds a colon, so no row is taken for it.
PACE = "pace"
# What a reading takes from a row, for a row kept to be read again later (no title and no other words of it).
_READ_FIELDS = ("id", "book", "state", "estimate_hours", "state_at", "wait_until", "waiting_on", "assignee", "machine", "done_at")


@dataclass(frozen=True, slots=True)
class _Row:
    item: Mapping[str, Any]
    # the keys of the rows it waits for, settled ones among them
    needs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Finish:
    """`at_ms` is None when neither reading gives a time. `left_out` counts the open rows that are in neither, `unestimated` the counted ones the chain
    takes as no time. `leading` is what the time hangs on: the key (`<book>:<id>`) of the first row of the longest chain that nobody is working on,
    `PACE` when the pace reading is the later one, None when there is no time."""

    at_ms: float | None
    left_out: int
    unestimated: int
    leading: str | None


@dataclass(frozen=True, slots=True)
class Reading:
    """One look at "Running": `finish` is None when no row is open. `open` are the keys of the open rows that are counted, `read` those of every row the
    time was worked out from (the counted ones and what they wait for), none that is left out. `spent` is how long each of them that is being worked
    on was taken to have been worked on."""

    finish: Finish | None
    open: frozenset[str]
    read: frozenset[str]
    spent: Mapping[str, float] = field(default_factory=dict)


def time_ms(text: str | None) -> float | None:
    """The moment of ISO 8601 text in milliseconds, None when it is none."""
    moment = parse_time(text)
    return None if moment is None else moment.timestamp() * 1000


def read_running(books: Sequence[Mapping[str, Any]], now_ms: float, *, only: Reading | None = None,
                 held: Mapping[str, float] | None = None) -> Reading:
    """The reading of the rows of "Running" at `now_ms`. With `only`, an earlier reading, the rows that were not in it are left out as if they had not
    been added: no open row but one that was counted then, and no waited-for row but one that was read then. With `held` it is the reading of the watch
    for a stall: the `spent` of the last look, which a stuck row keeps."""
    rows = _index(books)
    open_keys = [key for key, row in rows.items()
                 if _is_running(row.item) and row.item.get("state") != State.DONE and (only is None or key in only.open)]
    if not open_keys:
        return Reading(None, frozenset(), frozenset())

    def waited_by(key: str) -> list[str]:
        return [need for need in rows[key].needs if not _is_settled(rows[need].item) and (only is None or need in only.read)]

    spent: dict[str, float] = {}
    read = _with_waited(open_keys, waited_by)
    for key in read:
        item = rows[key].item
        taken = time_ms(item.get("state_at")) if item.get("state") == State.DOING else None
        if taken is not None:
            spent[key] = held[key] if held is not None and key in held and _is_stuck(item) else now_ms - taken
    finish, left_out = _finish(rows, open_keys, read, waited_by, spent, now_ms, watching=held is not None)
    counted = frozenset(read) - left_out
    return Reading(finish, frozenset(open_keys) - left_out, counted, {key: spent[key] for key in spent.keys() & counted})


def kept_books(books: Sequence[Mapping[str, Any]], reading: Reading, now_ms: float) -> list[dict[str, Any]]:
    """The part of `books` that `read_running` reads again for the rows of `reading`, taken at `now_ms`: those rows, the ones done lately that make the
    pace, and the lines between them."""
    kept = []
    for book in books:
        items = [item for item in book["items"] if _key(item) in reading.read or _is_in_pace(item, now_ms - PACE_WINDOW_MS)]
        numbers = {item["id"] for item in items}
        kept.append({"name": book["name"], "items": [_kept_row(item) for item in items], "links": [
            {name: link.get(name) for name in ("kind", "item_id", "other_id")} for link in book.get("links") or ()
            if link["kind"] == "depends" and link["item_id"] in numbers and link.get("other_id") in numbers]})
    return kept


def settled_keys(books: Sequence[Mapping[str, Any]]) -> set[str]:
    """The keys of the rows that are done or cancelled."""
    return {_key(item) for book in books for item in book["items"] if _is_settled(item)}


def _kept_row(item: Mapping[str, Any]) -> dict[str, Any]:
    run = item.get("run")
    return {**{name: item.get(name) for name in _READ_FIELDS}, "run": {name: run.get(name) for name in ("at", "seen", "stuck")} if run else None}


def _is_in_pace(item: Mapping[str, Any], since_ms: float) -> bool:
    """Whether the row was done at `since_ms` or later, as one that counts for the pace."""
    if not item.get("run") or item.get("machine") or item.get("state") != State.DONE:
        return False
    done = time_ms(item.get("done_at"))
    return done is not None and done >= since_ms


def _index(books: Sequence[Mapping[str, Any]]) -> dict[str, _Row]:
    """Every row of the books by its key. A line to a row that is not in its book (a book only named) holds no row."""
    index: dict[str, _Row] = {}
    for book in books:
        by_id = {item["id"]: item for item in book["items"]}
        needs: dict[int, list[str]] = {}
        for link in book.get("links") or ():
            if link["kind"] == "depends" and (other := by_id.get(link.get("other_id"))) is not None:
                needs.setdefault(link["item_id"], []).append(_key(other))
        for item in book["items"]:
            index[_key(item)] = _Row(item, tuple(needs.get(item["id"], ())))
    return index


def _key(item: Mapping[str, Any]) -> str:
    return f"{item['book']}:{item['id']}"


def _is_settled(item: Mapping[str, Any]) -> bool:
    return item.get("state") in CLOSED_STATES


def _is_running(item: Mapping[str, Any]) -> bool:
    run = item.get("run")
    return bool(run) and not run.get("seen") and item.get("state") != State.CANCELLED and not item.get("machine")


def _asks_operator(item: Mapping[str, Any]) -> bool:
    waits = (item.get("waiting_on") or "").strip().lower() == OPERATOR
    return not _is_settled(item) and (item.get("assignee") == OPERATOR or waits)


def _is_stuck(item: Mapping[str, Any]) -> bool:
    return bool((item.get("run") or {}).get("stuck"))


def _is_not_moving(item: Mapping[str, Any]) -> bool:
    return item.get("state") != State.DOING or _is_stuck(item)


def _ms_left(item: Mapping[str, Any], spent: float) -> float:
    """The time a row still takes: its estimate, less the time it has been worked on. A row with no estimate counts as none."""
    hours = item.get("estimate_hours")
    return 0 if hours is None else max(0, hours * MS_PER_HOUR - spent)


def _ms_held(item: Mapping[str, Any], now_ms: float) -> float:
    """How long from now a row cannot start because of the time it waits for."""
    until = time_ms(item.get("wait_until"))
    return 0 if until is None else max(0, until - now_ms)


def _with_waited(keys: Sequence[str], waited_by: Callable[[str], list[str]]) -> list[str]:
    """`keys` and every row they wait for, directly or through others, in the order the screen finds them (a circle is broken by that order)."""
    found: dict[str, None] = {}
    todo = list(keys)
    while todo:
        key = todo.pop()
        if key not in found:
            found[key] = None
            todo.extend(waited_by(key))
    return list(found)


def _in_order_of_needs(keys: Sequence[str], waited_by: Callable[[str], list[str]]) -> list[str]:
    """The keys with each after the ones it waits for. Rows that wait for each other in a circle are put in one by one."""
    order: list[str] = []
    placed: set[str] = set()
    rest = list(keys)
    while rest:
        ready = [key for key in rest if all(need in placed for need in waited_by(key))] or [rest[0]]
        order.extend(ready)
        placed.update(ready)
        rest = [key for key in rest if key not in placed]
    return order


def _finish(rows: Mapping[str, _Row], open_keys: Sequence[str], read: Sequence[str], waited_by: Callable[[str], list[str]],
            spent: Mapping[str, float], now_ms: float, *, watching: bool) -> tuple[Finish, set[str]]:
    """The finish of the open rows, and the keys of the rows left out of it."""
    left_out: set[str] = set()
    ends: dict[str, float] = {}
    for key in _in_order_of_needs(read, waited_by):
        item = rows[key].item
        needs = waited_by(key)
        if _asks_operator(item) or (not watching and _is_stuck(item)) or any(need in left_out for need in needs):
            left_out.add(key)
            continue
        ends[key] = max([_ms_held(item, now_ms), *(ends.get(need, 0) for need in needs)]) + _ms_left(item, spent.get(key, 0))
    counted = [key for key in open_keys if key not in left_out]
    chain = max([0, *(ends[key] for key in counted)])
    pace = _ms_by_pace(rows, open_keys, len(counted), now_ms)
    left = max(chain, pace)
    timed = left > 0 or (watching and bool(counted))
    leading = None
    if timed:
        leading = PACE if pace > chain else _first_not_moving(rows, counted, ends, waited_by, now_ms)
    unestimated = sum(1 for key in counted if rows[key].item.get("estimate_hours") is None)
    return Finish(now_ms + left if timed else None, len(open_keys) - len(counted), unestimated, leading), left_out


def _ms_by_pace(rows: Mapping[str, _Row], open_keys: Sequence[str], counted: int, now_ms: float) -> float:
    """The time the counted rows take at the pace rows were done lately, 0 when none was."""
    # when the run began: the middle of the times its open rows were started, so that a row added later does not begin it anew
    started = sorted(time_ms(rows[key].item["run"]["at"]) for key in open_keys)
    start = started[(len(started) - 1) // 2]
    # a run younger than the window has had only its own time to get rows done
    since = max(start, now_ms - PACE_WINDOW_MS)
    recent = sum(_is_in_pace(row.item, since) for row in rows.values())
    return counted * max(0, now_ms - since) / recent if recent else 0


def _first_not_moving(rows: Mapping[str, _Row], counted: Sequence[str], ends: Mapping[str, float], waited_by: Callable[[str], list[str]],
                      now_ms: float) -> str:
    """The row of the longest chain, nearest its start, that is not moving (not being worked on, or stuck); its start when every row of it is."""
    chain = [max(counted, key=lambda key: (ends[key], _is_not_moving(rows[key].item)))]
    while True:
        needs = [need for need in waited_by(chain[-1]) if need in ends and need not in chain]
        if not needs:
            break
        longest = max(needs, key=ends.__getitem__)
        # a row held by its own time for longer than anything before it takes begins the chain
        if ends[longest] < _ms_held(rows[chain[-1]].item, now_ms):
            break
        chain.append(longest)
    return next((key for key in reversed(chain) if _is_not_moving(rows[key].item)), chain[-1])
