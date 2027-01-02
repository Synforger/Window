"""The three estimates of a task as a write of it and the day's look have them: what a tab gives is kept as what it read
(`estimate_read`) and the row takes it corrected by how far the done tasks were off (`rules/estimate_hours.py`, `rules/estimate_pct.py`).
With `estimate_why` the given numbers stand; the operator's stand and are never moved. A number sent back as the row holds it is no new
read. Once a day in Japan every open task is corrected again from what it was read at, never from the value itself; a share whose account
cannot be weighed stays as read and is tried again at each look. Used by `service/item_insert.py`, `service/item_service.py` and
`doors/estimate_refresh_door.py`.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from backend.deck.item import ESTIMATE_FIELDS, Item
from backend.deck.rules.dates import parse_time
from backend.deck.rules.estimate_hours import SOURCE_OPERATOR, SOURCE_RECORDS, SOURCE_TAB, corrected
from backend.deck.rules.estimate_pct import factors
from backend.deck.rules.estimate_rollup import rolled_up
from backend.deck.rules.spent_part import CHILDREN, HEAD, SIDES, japan_day
from backend.deck.service.estimate_sample_service import done_amounts, done_hours, seconds
from backend.deck.service.spent_service import row_scales, stamp_estimates
from backend.deck.store import event_log, item_rows
from backend.deck.store.deck_database import DeckDatabase, scales_of_book
from backend.deck.vocabulary import CLOSED_STATES, EventKind, Level, WriterKind
from backend.deck.writer import CHECK_WRITER, Writer

AUTO_RECORDS = "records"
# The decimals of a corrected %, and the least a share read above 0 is put at.
PCT_DIGITS = 4
PCT_FLOOR = 0.0001
_PCT_FIELDS = tuple(f"estimate_{side}_pct" for side in SIDES)
# The keys of the basis that are the hours'; the shares' are under the name of their side.
_HOURS_BASIS = ("factor", "count", "group", "first")


class _Book:
    """The done tasks and the table of accounts of one book, read once for the rows of one write."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        read = scales_of_book(connection)
        self._source: Any = None if read is None else read()
        self._hours = self._amounts = None

    def has_table(self) -> bool:
        return self._source is not None

    def hours(self) -> list:
        self._hours = done_hours(self.connection) if self._hours is None else self._hours
        return self._hours

    def amounts(self) -> list:
        if self._amounts is None:
            self._amounts = done_amounts(self.connection, self._source.weight_of)
        return self._amounts

    def costs(self, writer: Writer, item: Item) -> dict[str, float | None]:
        """What 1% of the account each side of the row is paid from costs; None where that cannot be said."""
        if self._source is None:
            return dict.fromkeys(SIDES)
        scales = row_scales(self.connection, writer, item, lambda: self._source)
        return {HEAD: scales.head.cost_per_pct, CHILDREN: scales.children.cost_per_pct}


def takes_read(item: Item) -> bool:
    return item.level is Level.TASK and item.permanent_key is None and item.source_name is None and not item.is_operators_task


def for_new_row(connection: sqlite3.Connection, now: str, writer: Writer, item: Item) -> Item:
    given = [name for name in ESTIMATE_FIELDS if getattr(item, name) is not None]
    if writer.is_human:
        return item.with_changes(estimate_source=SOURCE_OPERATOR if given else None, estimate_why=None)
    if not takes_read(item) or not given:
        return item
    return item.with_changes(**_read(_Book(connection), now, writer, item, given, item.estimate_why))


def for_write(connection: sqlite3.Connection, now: str, writer: Writer, before: Item, values: dict[str, Any], *,
              by_decision: bool = False) -> dict[str, Any]:
    """The fields a write of `before` puts, with what it means for the estimates. `by_decision` is a write the operator decided."""
    given = [name for name in ESTIMATE_FIELDS if name in values]
    changed = [name for name in given if values[name] != getattr(before, name)]
    if writer.is_human or by_decision:
        if not changed:
            return values
        read, basis = _loaded(before)
        # what the operator wrote is read no more: their hours, or both shares when they write one
        if "estimate_hours" in changed:
            read.pop("hours", None)
            basis = {name: value for name, value in basis.items() if name not in _HOURS_BASIS}
        if set(changed) & set(_PCT_FIELDS):
            for side in SIDES:
                read.pop(side, None)
                basis.pop(side, None)
        return {**values, "estimate_source": SOURCE_OPERATOR, "estimate_why": None, "estimate_read": _dumped(read),
                "estimate_basis": _dumped(basis)}
    after = before.with_changes(**values)
    why = (values.get("estimate_why") or "").strip()
    # a value sent back as it is, is no new read: reading a corrected one would correct it twice
    new = [name for name in changed if values[name] is not None]
    if not (new or (why and given)) or not takes_read(after):
        return values
    return {**values, **_read(_Book(connection), now, writer, after, new, why)}


def refresh(database: DeckDatabase) -> int:
    """Correct the open tasks again from what they were read at: all of them once a day in Japan, and at every look the ones whose shares
    are not corrected yet. No line of the record but the one that sorts a row whose values change, and no new `updated_at`. → how many
    rows were written."""
    now = database.now()
    day = japan_day(parse_time(now))
    with database.transaction() as connection:
        whole = item_rows.estimates_refreshed_on(connection) != day
        written = _refresh_rows(connection, now, whole)
        if whole:
            item_rows.note_estimates_refreshed(connection, day)
    return written


def _refresh_rows(connection: sqlite3.Connection, now: str, whole: bool) -> int:
    """Everything is worked out before the first write: a line of the record written on the way would make each later read of the
    record take the whole of it again."""
    items = {item.id: item for item in item_rows.list_all(connection)}
    book = _Book(connection)
    summed = {item.parent_id for item in items.values() if any(getattr(item, name) is not None for name in ESTIMATE_FIELDS)}
    changed: dict[int, Item] = {}
    # the rows sorted now, with the numbers whose old values a line of the record keeps
    sorted_rows: dict[int, tuple[str, ...]] = {}
    for item in items.values():
        if item.state in CLOSED_STATES or not takes_read(item) or item.id in summed or item.estimate_source == SOURCE_TAB:
            continue
        read, basis = _loaded(item)
        unsorted = item.estimate_source is None and any(getattr(item, name) is not None for name in ESTIMATE_FIELDS)
        missing = item.estimate_source is not None and any(getattr(item, f"estimate_{side}_pct") is not None and side not in basis
                                                           for side in SIDES)
        if not (unsorted or missing or (whole and item.estimate_source is not None)):
            continue
        after = _sorted_row(book, now, item) if unsorted else _again(book, now, item, read, basis, hours=whole)
        if after != item:
            changed[after.id] = after
            if unsorted or (missing and not any(side in read for side in SIDES)):
                sorted_rows[after.id] = ESTIMATE_FIELDS if unsorted else _PCT_FIELDS
    rows = {**items, **changed}
    for parent_id in [item.parent_id for item in changed.values()]:
        for parent in rolled_up(rows, parent_id):
            rows[parent.id] = changed[parent.id] = parent
    stamped = []
    for after in changed.values():
        sides = [side for side in SIDES if getattr(items[after.id], f"estimate_{side}_pct") != getattr(after, f"estimate_{side}_pct")]
        stamped.append((after, sides, row_scales(connection, CHECK_WRITER, after, lambda: book._source) if sides and book._source else None))
    for after, sides, scales in stamped:
        item_rows.replace(connection, after)
        if scales is not None:
            stamp_estimates(connection, after, sides, scales)
    for item_id, names in sorted_rows.items():
        gone = {name: {"from": getattr(items[item_id], name), "to": getattr(rows[item_id], name)} for name in names
                if getattr(items[item_id], name) != getattr(rows[item_id], name)}
        if gone:
            event_log.append(connection, item_id, now, CHECK_WRITER, EventKind.ESTIMATE_CHANGED, {**gone, "auto": AUTO_RECORDS})
    return len(changed)


def _sorted_row(book: _Book, now: str, item: Item) -> Item:
    """A row from before the source was kept: what a tab wrote last becomes its read, what the operator wrote stays theirs."""
    hours_theirs = _last_wrote(book.connection, item, ("estimate_hours",)) is WriterKind.HUMAN
    shares_theirs = _last_wrote(book.connection, item, _PCT_FIELDS) is WriterKind.HUMAN
    names = [name for name in ESTIMATE_FIELDS if getattr(item, name) is not None
             and not (hours_theirs if name == "estimate_hours" else shares_theirs)]
    if not names:
        return item.with_changes(estimate_source=SOURCE_OPERATOR)
    found = _read(book, now, CHECK_WRITER, item, names, None)
    # the row says one source: a row that keeps a number of the operator's says so
    return item.with_changes(**{**found, **({"estimate_source": SOURCE_OPERATOR} if hours_theirs or shares_theirs else {})})


def _again(book: _Book, now: str, item: Item, read: dict, basis: dict, *, hours: bool) -> Item:
    """The row corrected again from its read (`hours`: the hours too, which is once a day). Shares nobody read yet (a row whose hours
    alone were) are read as they are, unless the operator wrote them."""
    names = ["estimate_hours"] if hours and "hours" in read else []
    names += [f"estimate_{side}_pct" for side in SIDES if side in read]
    if not any(side in read for side in SIDES) and _last_wrote(book.connection, item, _PCT_FIELDS) is not WriterKind.HUMAN:
        shares = [name for name in _PCT_FIELDS if getattr(item, name) is not None]
        names += shares
    else:
        shares = []
    if not names:
        return item
    found, found_basis = _corrected(book, now, CHECK_WRITER, item,
                                    {**read, **{side: {"pct": getattr(item, f"estimate_{side}_pct"), "cost": None}
                                                for side in SIDES if f"estimate_{side}_pct" in shares}}, basis, names)
    return item.with_changes(**found, estimate_basis=_dumped(found_basis[1]), estimate_read=_dumped(found_basis[0]))


def _read(book: _Book, now: str, writer: Writer, item: Item, names: list[str], why: str | None) -> dict[str, Any]:
    """The fields of a row whose tab read the numbers `names` of it anew (they stand in `item`)."""
    read, basis = _loaded(item)
    costs = book.costs(writer, item)
    for name in names:
        if name == "estimate_hours":
            read["hours"] = item.estimate_hours
            basis = {key: value for key, value in basis.items() if key not in _HOURS_BASIS}
        else:
            side = _side_of(name)
            read[side] = {"pct": getattr(item, name), "cost": costs[side]}
            basis.pop(side, None)
    if why and why.strip():
        return {**{name: getattr(item, name) for name in names}, "estimate_source": SOURCE_TAB, "estimate_why": why.strip(),
                "estimate_read": _dumped(read), "estimate_basis": None}
    found, (read, basis) = _corrected(book, now, writer, item, read, basis, names)
    return {**found, "estimate_source": SOURCE_RECORDS, "estimate_why": None, "estimate_read": _dumped(read),
            "estimate_basis": _dumped(basis)}


def _corrected(book: _Book, now: str, writer: Writer, item: Item, read: dict, basis: dict,
               names: list[str]) -> tuple[dict[str, float], tuple[dict, dict]]:
    """The values of the numbers `names` of the row from its reads, and the read and the basis as they are then."""
    found: dict[str, float] = {}
    read, basis = dict(read), dict(basis)
    age = seconds(item.created_at or now, now)
    if "estimate_hours" in names and read.get("hours") is not None:
        hours = corrected(book.hours(), read["hours"], (item.estimate_children_pct or 0) > 0, age)
        found["estimate_hours"] = hours.hours
        basis.update(factor=round(hours.factor, 4), count=hours.count, group=hours.group, first=basis.get("first", hours.hours))
    sides = [side for side in SIDES if f"estimate_{side}_pct" in names and (read.get(side) or {}).get("pct") is not None]
    if not sides:
        return found, (read, basis)
    costs = book.costs(writer, item)
    weights = {}
    for side in SIDES:
        kept = read.get(side) or {"pct": getattr(item, f"estimate_{side}_pct"), "cost": None}
        pct = kept["pct"] or 0
        cost = kept["cost"] or costs[side]
        weights[side] = 0.0 if pct == 0 else None if cost is None else pct * cost
        if side in read:
            read[side] = {"pct": kept["pct"], "cost": cost}
    if not book.has_table() or None in weights.values() or any(weights[side] and not costs[side] for side in sides):
        # no scale: the read stands as it is, and the missing basis brings the next look back to it
        found.update({f"estimate_{side}_pct": read[side]["pct"] for side in sides})
        return found, (read, basis)
    said = factors(book.amounts(), weights[HEAD], weights[CHILDREN], age)
    for side in sides:
        factor = getattr(said, side)
        as_read = 0.0 if not weights[side] else weights[side] / costs[side]
        if as_read <= 0 or (factor == 1.0 and read[side]["cost"] == costs[side]):
            value = read[side]["pct"]  # nothing to correct (a negative one stays, and is refused)
        else:
            value = max(round(as_read * factor, PCT_DIGITS), PCT_FLOOR)
        found[f"estimate_{side}_pct"] = value
        basis[side] = {"factor": round(factor, 4), "read": round(as_read, PCT_DIGITS), "count": said.count, "group": said.group,
                       "first": (basis.get(side) or {}).get("first", value)}
    return found, (read, basis)


def _last_wrote(connection: sqlite3.Connection, item: Item, names: tuple[str, ...]) -> WriterKind | None:
    """Who wrote one of the fields `names` of the row last: the line that changed one, or the row's making."""
    return next((event.writer_kind for event in reversed(event_log.read(connection, item.id))
                 if event.kind is EventKind.CREATED or (event.kind is EventKind.ESTIMATE_CHANGED and set(names) & set(event.payload))),
                None)


def _side_of(name: str) -> str:
    return HEAD if name == f"estimate_{HEAD}_pct" else CHILDREN


def _loaded(item: Item) -> tuple[dict, dict]:
    return json.loads(item.estimate_read or "{}"), json.loads(item.estimate_basis or "{}")


def _dumped(value: dict) -> str | None:
    return json.dumps(value) if value else None
