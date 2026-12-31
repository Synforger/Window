"""Filling the actuals of a row that is being done from the cost records of the conversations it was worked in: the head's %
is the row's share of what the conversations of a tab cost while it had the row in hand (`rules/tab_hands.py`,
`rules/actual_span.py`: the work of a tab is shared equally among the rows it has in hand), the children's % what the child tabs
opened for the row cost up to the done (shared equally with the other rows they were opened for), and the row's share of what
the child tabs that keep no rows, opened in those stretches (and theirs), cost up to the done, the hours the row's share of the
time the tab answered. The cost in dollars is divided by the dollars that
make 1% of the window of the account that pays it (`doors/yardstick.py`, the tier that holds the row), so what is written is a % and never dollars. Only the values the done
was given none for are filled, so a value that was given wins, and each is a line of the record that says it was filled in by
itself; what each filled value is made of by account and day goes with it (`spent_count.py`). A stretch of a tab of the other machine (`<machine>:<tab id>`) is counted by that machine (`actual_peer.py`), and the % of the machines
add up. When a value cannot be counted (no record, no price table, no yardstick for the account, an answer with no price, a record in the stretch whose parent is
not known, a machine that does not answer) nothing is written for it and the reason is a code (`actuals_not_filled:<reason>`) that is added to the refusal that
follows; a tab whose own record is not found has its children left uncounted too. A count reads a record, the notes of the tabs and the yardstick once
(`Reads`), and a caller that counts many rows hands the same reads, and the same lines of the book (`BookLines`), to each. Reads the conversation records and the price table; called by
`routes/deck.py` and `routes/deck_operator.py`, `count_here` by `routes/deck_peer.py`, and the count by machine by
`doors/running_count.py` and `doors/past_split.py`.
"""
from __future__ import annotations

import functools
import json
import logging
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Iterable, Mapping, NamedTuple, Sequence

from backend._common import config as _config
from backend.deck.doors import actual_peer, spent_count
from backend.deck.doors.yardstick import Yardstick
from backend.deck.item import ACTUAL_FIELDS
from backend.deck.refused import Refused
from backend.deck.relay.relayed_caller import TAB_SEPARATOR
from backend.deck.rules import actual_span, tab_hands
from backend.deck.rules.actual_counted import ActualCounted
from backend.deck.rules.actual_span import SECONDS_PER_HOUR, WorkSpan
from backend.deck.rules.dates import parse_time
from backend.deck.rules.outlook_window import holder_of
from backend.deck.rules.required_fields import entry_value_problems
from backend.deck.rules.spent_part import ACTUAL_PARTS, CHILDREN, HEAD, SpentPart, japan_day
from backend.deck.service import item_service, read_service
from backend.deck.service.change_result import ChangeResult
from backend.deck.store.deck_database import DeckDatabase, book_name_of
from backend.deck.store.scale import RowScales, Scale
from backend.deck.vocabulary import State
from backend.deck.writer import Writer
from backend.jsonl import tab_records
from backend.jsonl.head_records import head_records
from backend.usage import record_cost

logger = logging.getLogger(__name__)

CODE = "actuals_not_filled"
PCT_DECIMALS = 4
HOURS_DECIMALS = 4
#: Before every record there is: what a child tab opened for a row uses is the row's from its first answer on
EVER = datetime.min.replace(tzinfo=timezone.utc)


@dataclass
class _Costs:
    """What the stretches of the tabs of this machine cost, in USD. A value is None when it could not be counted, and `why` says why (by field)."""

    head_cost: float | None = 0.0
    children_cost: float | None = 0.0
    hours: float | None = 0.0
    why: dict[str, str] = field(default_factory=dict)
    substituted: dict[str, dict[str, str]] = field(default_factory=dict)
    head_uses: list[spent_count.Use] = field(default_factory=list)
    children_uses: list[spent_count.Use] = field(default_factory=list)
    work_uses: list[spent_count.Use] = field(default_factory=list)
    missing: bool = False


@dataclass(frozen=True)
class Fill:
    """What the cost records give for a done: `values` (`{actual field: value}`) for the actuals it was given none for that
    could be counted, `reasons` (`actuals_not_filled:<why>`) for those that could not, for a value that counts models
    at another's price those models (`{actual field: {model: that one}}`), and `parts`, what the values are made of."""

    values: dict[str, float]
    reasons: list[str]
    substituted: Mapping[str, dict[str, str]] = field(default_factory=lambda: MappingProxyType({}))
    parts: tuple[SpentPart, ...] = field(default=(), compare=False)


class _Answered(NamedTuple):
    record: Path
    message_id: str
    producer: str
    at: datetime


class BookLines(NamedTuple):
    """What the stretches of every row of a book are cut from (`lines_of`): the name of the book, what each tab had in hand
    and when rows were done."""

    book: str
    held: list[tab_hands.InHand]
    done: dict[int, list[datetime]]


class _Record(NamedTuple):
    """What a count takes from one record: the answers with their cost, and of every answer that has a time its message id,
    the session that made it and the time."""

    costed: record_cost.Answers
    timed: tuple[tuple[object, str, datetime], ...]


class _Timeline(NamedTuple):
    """The answers of the records of a tab (`_answers`) and their times in order."""

    answers: list[_Answered]
    times: actual_span.TimeOrder


class Reads(NamedTuple):
    """The reads a count makes of the records, of the notes of the tabs and of the yardstick (`reads_once`), each made when
    first asked for and kept for as long as this value is."""

    prices: Callable[[], dict | None]
    tabs: Callable[[], list[tab_records.Held]]
    noted: Callable[[str], list[Path]]
    head: Callable[[str], list[Path]]
    record: Callable[[Path], _Record]
    first_time: Callable[[Path], datetime | None]
    timeline: Callable[[tuple[Path, ...]], _Timeline]
    yardstick: Callable[[], Yardstick]


def reads_once() -> Reads:
    """Reads that make each of them once. A look over many rows hands one to every row and drops it at its end."""
    prices = functools.cache(lambda: record_cost.load_prices(_config.MODEL_PRICES_PATH))
    tabs = functools.cache(tab_records.held_records)
    noted = functools.cache(lambda tab: [held.path for held in tabs() if held.tab == tab])
    record = functools.cache(lambda path: _read_record(path, prices()))
    return Reads(prices, tabs, noted, functools.cache(lambda tab: head_records(tab, noted(tab))), record,
                 functools.cache(_first_time), functools.cache(lambda paths: _timeline(paths, record)),
                 functools.cache(Yardstick.read))


def done_with_fill(database: DeckDatabase, writer: Writer, item_id: int, *, evidence: str | None = None, at: str | None = None) -> ChangeResult:
    """Move the row to done, the actuals it was given none for counted first from the records (outside the transaction, so that the
    file is held only for the write) and written in the same transaction as the move: a done that is refused for any reason leaves
    no value and no line of the record behind. A refusal for a missing actual says in its codes why the value could not be
    filled."""
    stamped = database.stamp(at)
    fill = fill_values(database, item_id, at=stamped)
    try:
        return item_service.move_state(database, writer, item_id, State.DONE, evidence=evidence, filled=fill.values,
                                       substituted=fill.substituted, spent=fill.parts, at=stamped)
    except Refused as error:
        if fill.reasons and any(code.startswith("missing_field:actual_") for code in error.codes):
            raise Refused([*error.codes, *fill.reasons]) from error
        raise


def fill_values(database: DeckDatabase, item_id: int, *, at: str | None = None) -> Fill:
    """Count the actuals the done of the row `item_id` at `at` was given none for. Reads only; nothing is written."""
    item = read_service.get_item(database, item_id)
    if item is None:
        return Fill({}, [])
    missing = [code.split(":", 1)[1] for code in entry_value_problems(item.with_changes(state=State.DONE))
               if code.startswith("missing_field:actual_")]
    if not missing:
        return Fill({}, [])
    spans = spans_of(database, item_id, parse_time(database.stamp(at)))
    if not spans:
        return Fill({}, [f"{CODE}:no_stretch"])
    items = read_service.list_items(database)
    counted = _count_on_every_machine(spans, holder_of(item, {row.id: row for row in items}))
    if counted.blocked:
        return Fill({}, [f"{CODE}:{counted.blocked}"])
    found = {name: round(value, PCT_DECIMALS if name.endswith("_pct") else HOURS_DECIMALS)
             for name, value in counted.values.items() if name in missing and value is not None}
    return Fill(found, [f"{CODE}:{counted.why[name]}" for name in ACTUAL_FIELDS if name in missing and name not in found and name in counted.why],
                {name: models for name, models in counted.substituted.items() if name in found}, tuple(counted.parts or ()))


def lines_of(database: DeckDatabase) -> BookLines:
    """The lines of the book as they are now, made into what the stretches are cut from. Reads the whole record of the book."""
    with database.reading() as connection:
        book = book_name_of(connection)
    events = read_service.events_of(database)
    return BookLines(book, tab_hands.in_hand(events, _local_tab), tab_hands.done_moments(events))


def spans_of(database: DeckDatabase, item_id: int, end: datetime | None, lines: BookLines | None = None) -> list[WorkSpan]:
    """The stretches counted for the row `item_id` up to `end`. `lines` is for a caller that asks for many rows; None reads
    them here."""
    if end is None:
        return []
    lines = lines_of(database) if lines is None else lines
    return actual_span.work_spans(lines.held, item_id, end, f"{lines.book}#{item_id}" if lines.book else "", lines.done)


def _local_tab(tab: str) -> str:
    """`tab` without the name of this machine, for a line that names one of this machine's tabs with it."""
    machine, separator, local = tab.partition(TAB_SEPARATOR)
    return local if separator and machine == _config.MACHINE_NAME else tab


def _count_on_every_machine(spans: list[WorkSpan], holder: str | None) -> ActualCounted:
    """The stretches of every machine (`count_by_machine`), added up."""
    total = ActualCounted()
    for _machine, counted in count_by_machine(spans, holder):
        total.add(counted)
    return total


def count_by_machine(spans: list[WorkSpan], holder: str | None, away: set[str] | None = None,
                     reads: Reads | None = None) -> list[tuple[str | None, ActualCounted]]:
    """The stretches of the tabs of each machine counted by that machine: None for this one, whose records are read here.
    Every value counted comes with its parts. `away` and `reads` are for a caller that counts many rows in one look: the
    machines that did not answer are added to `away` and are not asked again, so that one that sleeps is waited for once, and
    what `reads` has read is not read again."""
    away = set() if away is None else away
    reads = reads_once() if reads is None else reads
    here: list[WorkSpan] = []
    there: dict[str, list[WorkSpan]] = {}
    for span in spans:
        machine, separator, tab = span.tab.partition(TAB_SEPARATOR)
        if separator:
            there.setdefault(machine, []).append(span._replace(tab=tab))
        else:
            here.append(span)
    found = [(None, _with_stand_ins(count_here(here, holder, reads=reads), here, holder, None, reads))] if here else []
    for machine, theirs in there.items():
        unreachable = actual_peer.unreachable(machine)
        answered = unreachable if machine in away else actual_peer.ask(machine, theirs, holder)
        if answered.blocked == unreachable.blocked:
            away.add(machine)
        found.append((machine, _with_stand_ins(answered, theirs, holder, machine, reads)))
    return found


def _with_stand_ins(counted: ActualCounted, spans: list[WorkSpan], holder: str | None, machine: str | None,
                    reads: Reads) -> ActualCounted:
    """`counted` with an assumed part for each value that came without parts (a machine whose version tells none, or a side
    whose accounts cannot all be weighed), and the parts of another machine under its name."""
    if counted.blocked:
        return counted
    parts = [part if machine is None else replace(part, machine=machine) for part in counted.parts or ()]
    lacking = {name: value if not any(part.side == side and getattr(part, measure) is not None for part in parts) else None
               for name, value in counted.values.items() for side, measure in (ACTUAL_PARTS[name],)}
    if any(value is not None for value in lacking.values()):
        writer = () if machine is None else (f"{machine}{TAB_SEPARATOR}{spans[0].tab}",)
        scales = reads.yardstick().scales_of(holder, *writer)
        parts += spent_count.stand_in_parts(lacking, scales, machine or scales.machine,
                                            japan_day(max(span.end for span in spans)))
    counted.parts = parts
    return counted


def count_here(spans: list[WorkSpan], holder: str | None, *, of_row: list[WorkSpan] | None = None,
               given: bool = True, reads: Reads | None = None) -> ActualCounted:
    """What the records of this machine give for the stretches `spans` of its tabs, each by the row's share of it, for a row
    the tier `holder` holds, as % of the windows of this machine's accounts. `of_row` is every stretch of the row on this
    machine when `spans` is a part of them: a child tab uses the time it has the row in hand as its head, not as a child.
    `given` says whether the child tabs opened for the row are counted too. Reads only."""
    reads = reads_once() if reads is None else reads
    prices = reads.prices()
    if prices is None:
        return ActualCounted(blocked="no_price_table")
    of_row = spans if of_row is None else of_row
    costs = _count(spans, of_row, prices, given, reads)
    yardstick = reads.yardstick()
    scales = yardstick.scales_of(holder)
    head_pct = _pct_of(costs, "actual_head_pct", costs.head_cost, scales.head)
    children_pct = _pct_of(costs, "actual_children_pct", costs.children_cost, scales.children)
    return ActualCounted({"actual_head_pct": head_pct, "actual_children_pct": children_pct, "actual_hours": costs.hours},
                         costs.why, costs.substituted, parts=_parts(costs, spans, of_row, scales, yardstick, head_pct, children_pct),
                         missing=costs.missing)


def _parts(costs: _Costs, spans: list[WorkSpan], of_row: list[WorkSpan], scales: RowScales, yardstick: Yardstick,
           head_pct: float | None, children_pct: float | None) -> list[SpentPart]:
    """What each counted value is made of. A side whose accounts cannot all be weighed has none (the write stands the
    account of the table in for it). A count with no stretches of its own (the child tabs opened for the row alone) has the
    parts of what it found and no part of 0."""
    if not (spans or of_row):
        return []
    day = japan_day(max(span.end for span in spans or of_row))
    found: list[SpentPart] = []
    for side, pct, uses in ((HEAD, head_pct, costs.head_uses), (CHILDREN, children_pct, costs.children_uses)):
        if pct is not None and (spans or uses):
            found += spent_count.pct_parts(side, uses, scales, lambda account: yardstick.weight_of(account), day) or []
    if costs.hours is not None and spans:
        found += spent_count.hour_parts(costs.work_uses, scales, day)
    return found


def _pct_of(costs: _Costs, name: str, cost: float | None, scale: Scale) -> float | None:
    """`cost` as a % of the window of `scale`; `None` when it was not counted (its reason is in `costs.why` already) or when the
    yardstick does not give the scale, which is then the reason of the field `name`."""
    if cost is None:
        return None
    pct = scale.pct_of(cost)
    if pct is None:
        costs.why[name] = "no_yardstick"
    return pct


def _unpriced(spent: record_cost.Spent) -> str:
    return f"unpriced_answers:{spent.unpriced}:{','.join(spent.unpriced_models)}"


def _count(spans: list[WorkSpan], of_row: list[WorkSpan], prices: dict, given: bool, reads: Reads) -> _Costs:
    counted = _Costs()
    by_tab: dict[str, list[WorkSpan]] = {}
    for span in spans:
        by_tab.setdefault(span.tab, []).append(span)
    for tab, mine in by_tab.items():
        _count_tab(counted, tab, mine, of_row, prices, reads)
    if given and of_row and of_row[0].row:
        _count_given(counted, of_row, prices, reads)
    return counted


def _count_tab(counted: _Costs, tab: str, mine: list[WorkSpan], of_row: list[WorkSpan], prices: dict, reads: Reads) -> None:
    """Add what `tab` and the child tabs it opened used in its stretches `mine`, which do not overlap."""
    head = reads.head(tab)
    counted.missing = counted.missing or any(not path.is_file() for path in reads.noted(tab))
    if not head:
        # the tab is not known here, so what it opened is not either: none of the three is a 0
        counted.head_cost = counted.children_cost = counted.hours = None
        counted.why.update(dict.fromkeys(ACTUAL_FIELDS, "no_record"))
        return
    # a record last written before the first stretch holds nothing of them: the conversations a tab left long ago are not read
    since = min(span.start for span in mine)
    head = [path for path in head if _written_since(path, since)]
    read = _answers_within(head, [(span.start, span.end) for span in mine], prices, reads)
    weighed = [(found, next(span.share for span in mine if span.start <= found.answer.at < span.end)) for found in read]
    _add_head(counted, weighed)
    if counted.hours is not None:
        answered, times = reads.timeline(tuple(head))
        for span in mine:
            counted.hours += actual_span.worked_hours(times, span) * span.share
            counted.work_uses += [spent_count.Use(answered[place].record, answered[place].message_id, answered[place].at,
                                                  answered[place].producer, seconds * span.share)
                                  for place, seconds in actual_span.worked_stretches(times, span)]
    _count_children(counted, tab, mine, of_row, prices, reads)


def _count_children(counted: _Costs, tab: str, mine: list[WorkSpan], of_row: list[WorkSpan], prices: dict, reads: Reads) -> None:
    """Add the row's share of what the child tabs of `tab` opened in its stretches used up to the done. Where the row is
    named, a child tab that keeps rows is left out: it is work of those rows (`_count_given`)."""
    family = tab_records.descendants_of(tab, reads.tabs())
    known = {row.tab for row in family}
    unplaced = {row.path for row in tab_records.unplaced(reads.tabs())
                if row.tab != tab and row.tab not in known and _opened_in([row.path], mine, reads) is not None}
    if unplaced:
        counted.children_cost = None
        counted.why["actual_children_pct"] = f"unplaced_records:{len(unplaced)}"
        return
    by_child: dict[str, list[Path]] = {}
    for row in family:
        if not (row.rows and mine[0].row):
            by_child.setdefault(row.tab, []).append(row.path)
    counted.missing = counted.missing or any(not row.path.is_file() for row in family)
    opened = {child: span for child, paths in by_child.items() if (span := _opened_in(paths, mine, reads)) is not None}
    child_of = {path: child for child in opened for path in by_child[child] if path.is_file()}
    window = (min(span.start for span in mine), max(span.children_end for span in mine))
    _add_children(counted, [(found, actual_span.child_share(opened[child_of[found.record]], found.answer.at))
                            for found in _answers_within(list(child_of), [window], prices, reads)
                            if not actual_span.is_head_time(child_of[found.record], found.answer.at, of_row)])


def _count_given(counted: _Costs, of_row: list[WorkSpan], prices: dict, reads: Reads) -> None:
    """Add what the child tabs opened for the row used up to the done, shared equally among the rows each was opened for."""
    row = of_row[0].row
    child_of: dict[Path, str] = {}
    share_of: dict[str, float] = {}
    for held in tab_records.keeping(row, reads.tabs()):
        share_of[held.tab] = 1 / len(held.rows)
        if held.path.is_file():
            child_of[held.path] = held.tab
        else:
            counted.missing = True
    window = (EVER, max(span.children_end for span in of_row))
    _add_children(counted, [(found, share_of[child_of[found.record]])
                            for found in _answers_within(list(child_of), [window], prices, reads)
                            if not actual_span.is_head_time(child_of[found.record], found.answer.at, of_row)])


def _add_head(counted: _Costs, weighed: Sequence[tuple[record_cost.Read, float]]) -> None:
    spent = record_cost.add_up(found for found, _ in weighed)
    counted.head_uses += _cost_uses(weighed)
    if spent.unpriced:
        counted.head_cost = None
        counted.why["actual_head_pct"] = _unpriced(spent)
    elif counted.head_cost is not None:
        counted.head_cost += sum(found.answer.cost * share for found, share in weighed)
        if spent.substituted:
            counted.substituted.setdefault("actual_head_pct", {}).update(spent.substituted)


def _add_children(counted: _Costs, weighed: Sequence[tuple[record_cost.Read, float]]) -> None:
    spent = record_cost.add_up(found for found, _ in weighed)
    counted.children_uses += _cost_uses(weighed)
    if spent.unpriced:
        counted.children_cost = None
        counted.why["actual_children_pct"] = _unpriced(spent)
    elif counted.children_cost is not None:
        counted.children_cost += sum(found.answer.cost * share for found, share in weighed)
        if spent.substituted:
            counted.substituted.setdefault("actual_children_pct", {}).update(spent.substituted)


def _cost_uses(weighed: Sequence[tuple[record_cost.Read, float]]) -> list[spent_count.Use]:
    return [spent_count.Use(record, str(answer.id or ""), answer.at, answer.producer, (answer.cost or 0.0) * share)
            for (record, answer), share in weighed]


def _opened_in(records: list[Path], spans: list[WorkSpan], reads: Reads) -> WorkSpan | None:
    """The stretch of `spans` the tab that has the records `records` was opened in: the first time of all of them falls in it,
    so that a tab that goes on in a new conversation is not opened again. None for a tab opened outside all of them."""
    held = [record for record in records if record.is_file()]
    since = min(span.start for span in spans)
    if not all(_written_since(record, since) for record in held):  # one left before the first stretch: the tab is older
        return None
    first = min((moment for record in held if (moment := reads.first_time(record)) is not None), default=None)
    return None if first is None else next((span for span in spans if span.start <= first < span.end), None)


def _written_since(record: Path, moment: datetime) -> bool:
    try:
        return record.stat().st_mtime >= moment.timestamp()
    except OSError:
        return False


def _first_time(record: Path) -> datetime | None:
    try:
        with record.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    stamp = json.loads(line).get("timestamp")
                except (ValueError, AttributeError):
                    continue
                if (moment := parse_time(stamp if isinstance(stamp, str) else None)) is not None:
                    return moment
    except OSError:
        logger.info("record not read for its first time: %s", record, exc_info=True)
    return None


def _read_record(record: Path, prices: dict) -> _Record:
    costed: list[record_cost.Answer] = []
    timed: list[tuple[object, str, datetime]] = []
    for row in record_cost.assistant_rows(record):
        if (answer := record_cost.answer_of_row(row, prices)) is not None:
            costed.append(answer)
        message = row.get("message")
        if row.get("type") != "assistant" or not isinstance(message, dict):
            continue
        moment = parse_time(row.get("timestamp") if isinstance(row.get("timestamp"), str) else None)
        if moment is not None:
            timed.append((message.get("id"), str(row.get("session_id") or ""), moment))
    return _Record(record_cost.by_time(costed), tuple(timed))


def _answers_within(records: list[Path], spans: list[tuple[datetime, datetime]], prices: dict, reads: Reads) -> list[record_cost.Read]:
    return record_cost.answers_within(records, spans, prices, read=lambda record: reads.record(record).costed)


def _timeline(records: tuple[Path, ...], read: Callable[[Path], _Record]) -> _Timeline:
    answered = _answers(records, read)
    return _Timeline(answered, actual_span.in_time_order([answer.at for answer in answered]))


def _answers(records: Iterable[Path], read: Callable[[Path], _Record]) -> list[_Answered]:
    """The answers the records hold that have a time, each once (a resumed conversation copies lines)."""
    seen: set[object] = set()
    found: list[_Answered] = []
    for record in records:
        for message_id, producer, moment in read(record).timed:
            if message_id in seen:
                continue
            seen.add(message_id)
            found.append(_Answered(record, str(message_id or ""), producer, moment))
    return found
