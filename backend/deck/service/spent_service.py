"""Keeps what is said by account in step with a write of a row: a changed estimate is stamped with the account it was
written for, a changed actual becomes the row's parts (those counted from the records, or else one assumed part for the
account of the table), and a row moved into done for the first time dates its assumed parts by that day. Runs inside the
transaction of the write. Used by `service/item_service.py`, `service/item_insert.py` and
`service/estimate_rollup_service.py`.
"""
from __future__ import annotations

import sqlite3
from typing import Sequence

from backend.deck.item import Item
from backend.deck.rules.account_use import Stamp
from backend.deck.rules.dates import parse_time
from backend.deck.rules.outlook_window import holder_of
from backend.deck.rules.spent_part import ACTUAL_PARTS, HEAD, SIDES, SpentPart, japan_day, replaced
from backend.deck.store import estimate_stamp_rows, event_log, item_rows, spent_part_rows
from backend.deck.store.deck_database import scales_of_book
from backend.deck.store.scale import RowScales, Scale
from backend.deck.vocabulary import EventKind, State

_NO_SCALES = RowScales(Scale(None, None), Scale(None, None))


def follow_amounts(connection: sqlite3.Connection, now: str, before: Item | None, after: Item, *,
                   counted: Sequence[SpentPart] = ()) -> None:
    """Bring the stamps and the parts of the row in step with what the write changed (`before` None for a new row).
    `counted` is what the records gave for the actuals this write fills."""
    estimates = [side for side in SIDES if _changed(before, after, f"estimate_{side}_pct")]
    actuals = [name for name in ACTUAL_PARTS if _changed(before, after, name)]
    if not estimates and not actuals:
        return
    scales = _row_scales(connection, after)
    for side in estimates:
        scale = scales.head if side == HEAD else scales.children
        kept = getattr(after, f"estimate_{side}_pct") is not None and (scale.account is not None or scale.cost_per_pct is not None)
        estimate_stamp_rows.write(connection, after.id or 0, side, Stamp(scale.account, scale.cost_per_pct) if kept else None)
    if not actuals:
        return
    parts = spent_part_rows.of_item(connection, after.id or 0)
    for name in actuals:
        side, measure = ACTUAL_PARTS[name]
        new = [part for part in counted if part.side == side and getattr(part, measure) is not None]
        if not new and getattr(after, name) is not None:
            new = [_assumed(side, measure, getattr(after, name), scales, now)]
        parts = replaced(parts, side, measure, new)
    spent_part_rows.replace(connection, after.id or 0, parts)


def date_first_done(connection: sqlite3.Connection, now: str, item_id: int) -> None:
    """Call before the line of a move into done is written: a row never done before dates what was written by hand by the
    day of this done."""
    done_before = any(event.kind is EventKind.STATE_CHANGED and event.payload.get("to") == State.DONE.value
                      for event in event_log.read(connection, item_id))
    if not done_before:
        spent_part_rows.date_assumed(connection, item_id, japan_day(parse_time(now)))


def _changed(before: Item | None, after: Item, name: str) -> bool:
    return (None if before is None else getattr(before, name)) != getattr(after, name)


def _row_scales(connection: sqlite3.Connection, item: Item) -> RowScales:
    """The scales of the tier that holds the row; none for a book whose opener gave no table."""
    read = scales_of_book(connection)
    if read is None:
        return _NO_SCALES
    rows = [item, *item_rows.ancestors_of(connection, item.parent_id)]
    return read().scales_of(holder_of(item, {row.id: row for row in rows}))


def _assumed(side: str, measure: str, value: float, scales: RowScales, now: str) -> SpentPart:
    scale = scales.head if side == HEAD else scales.children
    amounts = {"pct": value, "cost_per_pct": scale.cost_per_pct} if measure == "pct" else {"hours": value}
    return SpentPart(side, scale.account, scales.machine, japan_day(parse_time(now)), assumed=True, **amounts)
