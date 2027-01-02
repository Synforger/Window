"""Keeps what is said by account in step with the writes of a row. With a write: a changed estimate is stamped with the
account it was written for, a changed actual becomes the row's parts (those counted from the records, or else one assumed
part for the account of the table), and a row moved into done for the first time dates its assumed parts by that day; the
table is that of the machine of the tab that writes (the operator's write takes that of the tab that wrote the row last).
Beside the writes: what was counted of a row at work takes the place of what was counted before, the assumed parts of a
past row are shared out as the records say, and what was stamped while the other machine's table had not been received is
stamped again with it. Used by `service/item_service.py`, `service/item_insert.py`, `service/estimate_rollup_service.py`,
`doors/running_count.py`, `doors/past_split.py` and `doors/peer_accounts.py`.
"""
from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import NamedTuple, Protocol, Sequence

from backend.deck.item import Item
from backend.deck.rules.account_use import Stamp
from backend.deck.rules.dates import parse_time
from backend.deck.rules.last_writer import last_tab_writer
from backend.deck.rules.outlook_window import holder_of
from backend.deck.rules.spent_part import (ACTUAL_PARTS, HEAD, SIDES, SpentPart, japan_day, japan_hour, recounted,
                                           replaced, shared_out)
from backend.deck.store import estimate_stamp_rows, event_log, item_rows, spent_part_rows
from backend.deck.store.deck_database import DeckDatabase, scales_of_book
from backend.deck.store.scale import RowScales, Scale, ScaleSource, ScaleSourceReader
from backend.deck.vocabulary import EventKind, State, WriterKind
from backend.deck.writer import CHECK_WRITER_ID, Writer

_NO_SCALES = RowScales(Scale(None, None), Scale(None, None))


class MachineScales(ScaleSource, Protocol):
    """The scales by the machine of a tab, and which other machine a tab is on."""

    def machine_of(self, writer: str | None) -> str | None: ...


def follow_amounts(connection: sqlite3.Connection, now: str, writer: Writer, before: Item | None, after: Item, *,
                   counted: Sequence[SpentPart] = ()) -> None:
    """Bring the stamps and the parts of the row in step with what the write changed (`before` None for a new row).
    `counted` is what the records gave for the actuals this write fills."""
    estimates = [side for side in SIDES if _changed(before, after, f"estimate_{side}_pct")]
    actuals = [name for name in ACTUAL_PARTS if _changed(before, after, name)]
    if not estimates and not actuals:
        return
    scales = row_scales(connection, writer, after)
    stamp_estimates(connection, after, estimates, scales)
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


def stamp_estimates(connection: sqlite3.Connection, item: Item, sides: Sequence[str], scales: RowScales) -> None:
    """Keep, for each of `sides`, the account its estimate is written for and what 1% of that account cost, by `scales`."""
    for side in sides:
        scale = scales.head if side == HEAD else scales.children
        kept = getattr(item, f"estimate_{side}_pct") is not None and (scale.account is not None or scale.cost_per_pct is not None)
        stamp = Stamp(scale.account, scale.cost_per_pct, scales.provisional) if kept else None
        estimate_stamp_rows.write(connection, item.id or 0, side, stamp)


def date_first_done(connection: sqlite3.Connection, now: str, item_id: int) -> None:
    """Call before the line of a move into done is written: a row never done before dates what was written by hand by the
    day of this done."""
    done_before = any(event.kind is EventKind.STATE_CHANGED and event.payload.get("to") == State.DONE.value
                      for event in event_log.read(connection, item_id))
    if not done_before:
        spent_part_rows.date_assumed(connection, item_id, japan_day(parse_time(now)), japan_hour(parse_time(now)))


class Recounted(NamedTuple):
    """What `machine` counts now for the row `item_id`, for its actual fields `fields`."""

    item_id: int
    machine: str
    parts: Sequence[SpentPart]
    fields: Sequence[str]


def recount(database: DeckDatabase, counts: Sequence[Recounted]) -> int:
    """Put what each of `counts` says of a row at work in place of what its machine counted before, for those of its fields
    the row holds no value for. All of them are one write, and there is none when nothing would change; a row that left work
    or was given a value since it was counted is judged as it stands at the write. No line of the record is written. → how
    many rows changed."""
    with database.reading() as connection:
        if all(_recounted(connection, count) is None for count in counts):
            return 0
    changed: set[int] = set()
    with database.transaction() as connection:
        for count in counts:
            if (found := _recounted(connection, count)) is not None:
                spent_part_rows.replace(connection, count.item_id, found)
                changed.add(count.item_id)
    return len(changed)


def split_past(database: DeckDatabase, item_id: int, counted: Sequence[SpentPart], fields: Sequence[str]) -> bool:
    """Share the assumed amounts of the actual fields `fields` of a row out among the accounts and days `counted` shows,
    totals as they were, and note the row as looked at. → whether anything was shared out."""
    with database.transaction() as connection:
        parts = spent_part_rows.of_item(connection, item_id)
        shared = False
        for name in fields:
            side, measure = ACTUAL_PARTS[name]
            given = [part for part in parts if part.side == side and part.assumed and getattr(part, measure) is not None]
            among = [part for part in counted if part.side == side and getattr(part, measure) is not None]
            if given and (found := shared_out(given, among, measure)) is not None:
                parts = replaced(parts, side, measure, found)
                shared = True
        if shared:
            spent_part_rows.replace(connection, item_id, parts)
        estimate_stamp_rows.mark_past_split(connection, item_id)
        return shared


def settle_provisional(database: DeckDatabase, source: MachineScales) -> int:
    """Settle what was stamped before the other machine's table had been received: where the row's last tab is on a machine
    whose table is here now, its stamps and provisional parts take that table's account and weight (the % as they are);
    where it is on this machine they stand. → how many rows took another machine's."""
    with database.transaction() as connection:
        stamps = {item_id: {side: stamp for side, stamp in sides.items() if stamp.provisional}
                  for item_id, sides in estimate_stamp_rows.by_item(connection).items()}
        rows = {item_id for item_id, sides in stamps.items() if sides} | set(spent_part_rows.provisional_items(connection))
        taken = 0
        for item_id in sorted(rows):
            writer = last_tab_writer(event_log.read(connection, item_id))
            if source.machine_of(writer) is None:
                scales = None
            else:
                item = item_rows.get(connection, item_id)
                scales = source.scales_of(_holder(connection, item), writer)
                if scales.provisional:
                    continue
                taken += 1
            _settle_row(connection, item_id, stamps.get(item_id, {}), scales)
        return taken


def _recounted(connection: sqlite3.Connection, count: Recounted) -> list[SpentPart] | None:
    """The parts the row holds once `count` is in, None where the row stays as it is."""
    item = item_rows.get(connection, count.item_id)
    if item is None or item.state is not State.DOING:
        return None
    held = spent_part_rows.of_item(connection, count.item_id)
    found = recounted(held, count.machine, count.parts, [name for name in count.fields if getattr(item, name) is None])
    return None if sorted(found, key=repr) == sorted(held, key=repr) else found


def _settle_row(connection: sqlite3.Connection, item_id: int, stamps: dict[str, Stamp], scales: RowScales | None) -> None:
    """Take the provisional mark off the row's stamps and parts, giving them the accounts of `scales` where one is given."""
    for side, stamp in stamps.items():
        scale = None if scales is None else (scales.head if side == HEAD else scales.children)
        settled = replace(stamp, provisional=False) if scale is None else Stamp(scale.account, scale.cost_per_pct)
        estimate_stamp_rows.write(connection, item_id, side, settled)
    found = []
    for part in spent_part_rows.of_item(connection, item_id):
        if part.provisional:
            if scales is not None:
                scale = scales.head if part.side == HEAD else scales.children
                part = replace(part, account=scale.account, machine=scales.machine,
                               cost_per_pct=None if part.pct is None else scale.cost_per_pct)
            part = replace(part, provisional=False)
        found.append(part)
    spent_part_rows.replace(connection, item_id, found)


def _changed(before: Item | None, after: Item, name: str) -> bool:
    return (None if before is None else getattr(before, name)) != getattr(after, name)


def row_scales(connection: sqlite3.Connection, writer: Writer, item: Item, read: ScaleSourceReader | None = None) -> RowScales:
    """The scales of the tier that holds the row, by the machine of the tab that writes; none for a book whose opener gave
    no table. `read` gives the table in place of the book's own (a caller that asks for many rows reads it once)."""
    read = read or scales_of_book(connection)
    if read is None:
        return _NO_SCALES
    tab: str | None = writer.id
    if writer.kind is not WriterKind.TAB or writer.id == CHECK_WRITER_ID:
        tab = last_tab_writer(event_log.read(connection, item.id))
    # only a tab of another machine is named to the table: `<machine>:<tab id>`
    return read().scales_of(_holder(connection, item), tab) if tab and ":" in tab else read().scales_of(_holder(connection, item))


def _holder(connection: sqlite3.Connection, item: Item) -> str | None:
    rows = [item, *item_rows.ancestors_of(connection, item.parent_id)]
    return holder_of(item, {row.id: row for row in rows})


def _assumed(side: str, measure: str, value: float, scales: RowScales, now: str) -> SpentPart:
    scale = scales.head if side == HEAD else scales.children
    amounts = {"pct": value, "cost_per_pct": scale.cost_per_pct} if measure == "pct" else {"hours": value}
    return SpentPart(side, scale.account, scales.machine, japan_day(parse_time(now)), assumed=True,
                     provisional=scales.provisional, hour=japan_hour(parse_time(now)), **amounts)
