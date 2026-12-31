"""Filling the actuals of a row that is being done from the cost records of the conversations it was worked in: the head's %
is what the conversations of the tab that took the row up cost in the stretch (`rules/actual_span.py`), the children's % what the child
tabs it opened in the stretch (and theirs) cost up to the done, the hours the time that tab answered in it. The cost in dollars is divided by the dollars that
make 1% of the window of the account that pays it (`doors/yardstick.py`, the tier that holds the row), so what is written is a % and never dollars. Only the values the done
was given none for are filled, so a value that was given wins, and each is a line of the record that says it was filled in by
itself; what each filled value is made of by account and day goes with it (`spent_count.py`). A stretch of a tab of the other machine (`<machine>:<tab id>`) is counted by that machine (`actual_peer.py`), and the % of the machines
add up. When a value cannot be counted (no record, no price table, no yardstick for the account, an answer with no price, a record in the stretch whose parent is
not known, a machine that does not answer) nothing is written for it and the reason is a code (`actuals_not_filled:<reason>`) that is added to the refusal that
follows; a tab whose own record is not found has its children left uncounted too. Reads the conversation records and the price table; called by
`routes/deck.py` and `routes/deck_operator.py`, `count_here` by `routes/deck_peer.py`, and the count by machine by
`doors/running_count.py` and `doors/past_split.py`.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Iterable, Mapping, NamedTuple

from backend._common import config as _config
from backend.deck.doors import actual_peer, spent_count
from backend.deck.doors.yardstick import Yardstick
from backend.deck.item import ACTUAL_FIELDS
from backend.deck.refused import Refused
from backend.deck.relay.relayed_caller import TAB_SEPARATOR
from backend.deck.rules import actual_span
from backend.deck.rules.actual_counted import ActualCounted
from backend.deck.rules.actual_span import WorkSpan
from backend.deck.rules.dates import parse_time
from backend.deck.rules.outlook_window import holder_of
from backend.deck.rules.required_fields import entry_value_problems
from backend.deck.rules.spent_part import ACTUAL_PARTS, CHILDREN, HEAD, SpentPart, japan_day
from backend.deck.service import item_service, read_service
from backend.deck.service.change_result import ChangeResult
from backend.deck.store.deck_database import DeckDatabase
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


def spans_of(database: DeckDatabase, item_id: int, end: datetime | None) -> list[WorkSpan]:
    """The stretches counted for the row `item_id` up to `end`."""
    starts = [point._replace(tab=_local_tab(point.tab)) for point in actual_span.start_points(read_service.events_of(database))]
    return actual_span.work_spans(starts, item_id, end) if end is not None else []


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


def count_by_machine(spans: list[WorkSpan], holder: str | None, away: set[str] | None = None) -> list[tuple[str | None, ActualCounted]]:
    """The stretches of the tabs of each machine counted by that machine: None for this one, whose records are read here.
    Every value counted comes with its parts. `away` is for a caller that counts many rows in one look: the machines that did
    not answer are added to it and are not asked again, so that one that sleeps is waited for once."""
    away = set() if away is None else away
    here: list[WorkSpan] = []
    there: dict[str, list[WorkSpan]] = {}
    for span in spans:
        machine, separator, tab = span.tab.partition(TAB_SEPARATOR)
        if separator:
            there.setdefault(machine, []).append(span._replace(tab=tab))
        else:
            here.append(span)
    found = [(None, _with_stand_ins(count_here(here, holder), here, holder, None))] if here else []
    for machine, theirs in there.items():
        unreachable = actual_peer.unreachable(machine)
        answered = unreachable if machine in away else actual_peer.ask(machine, theirs, holder)
        if answered.blocked == unreachable.blocked:
            away.add(machine)
        found.append((machine, _with_stand_ins(answered, theirs, holder, machine)))
    return found


def _with_stand_ins(counted: ActualCounted, spans: list[WorkSpan], holder: str | None, machine: str | None) -> ActualCounted:
    """`counted` with an assumed part for each value that came without parts (a machine whose version tells none, or a side
    whose accounts cannot all be weighed), and the parts of another machine under its name."""
    if counted.blocked:
        return counted
    parts = [part if machine is None else replace(part, machine=machine) for part in counted.parts or ()]
    lacking = {name: value if not any(part.side == side and getattr(part, measure) is not None for part in parts) else None
               for name, value in counted.values.items() for side, measure in (ACTUAL_PARTS[name],)}
    if any(value is not None for value in lacking.values()):
        writer = () if machine is None else (f"{machine}{TAB_SEPARATOR}{spans[0].tab}",)
        scales = Yardstick.read().scales_of(holder, *writer)
        parts += spent_count.stand_in_parts(lacking, scales, machine or scales.machine,
                                            japan_day(max(span.end for span in spans)))
    counted.parts = parts
    return counted


def count_here(spans: list[WorkSpan], holder: str | None) -> ActualCounted:
    """What the records of this machine give for the stretches `spans` of its tabs, for a row the tier `holder` holds, as
    % of the windows of this machine's accounts. Reads only."""
    prices = record_cost.load_prices(_config.MODEL_PRICES_PATH)
    if prices is None:
        return ActualCounted(blocked="no_price_table")
    costs = _count(spans, prices)
    yardstick = Yardstick.read()
    scales = yardstick.scales_of(holder)
    head_pct = _pct_of(costs, "actual_head_pct", costs.head_cost, scales.head)
    children_pct = _pct_of(costs, "actual_children_pct", costs.children_cost, scales.children)
    return ActualCounted({"actual_head_pct": head_pct, "actual_children_pct": children_pct, "actual_hours": costs.hours},
                         costs.why, costs.substituted, parts=_parts(costs, spans, scales, yardstick, head_pct, children_pct),
                         missing=costs.missing)


def _parts(costs: _Costs, spans: list[WorkSpan], scales: RowScales, yardstick: Yardstick, head_pct: float | None,
           children_pct: float | None) -> list[SpentPart]:
    """What each counted value is made of. A side whose accounts cannot all be weighed has none (the write stands the
    account of the table in for it)."""
    if not spans:
        return []
    day = japan_day(max(span.end for span in spans))
    found: list[SpentPart] = []
    for side, pct, uses in ((HEAD, head_pct, costs.head_uses), (CHILDREN, children_pct, costs.children_uses)):
        if pct is not None:
            found += spent_count.pct_parts(side, uses, scales, lambda account: yardstick.weight_of(account), day) or []
    if costs.hours is not None:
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


def _count(spans: list[WorkSpan], prices: dict) -> _Costs:
    counted = _Costs()
    for span in spans:
        head = head_records(span.tab)
        counted.missing = counted.missing or any(not path.is_file() for path in tab_records.of(span.tab))
        if not head:
            # the tab is not known here, so what it opened is not either: none of the three is a 0
            counted.head_cost = counted.children_cost = counted.hours = None
            counted.why.update(dict.fromkeys(ACTUAL_FIELDS, "no_record"))
            continue
        # a record last written before the stretch holds nothing of it: the conversations a tab left long ago are not read
        head = [path for path in head if _written_since(path, span.start)]
        read = record_cost.answers_within(head, [(span.start, span.end)], prices)
        spent = record_cost.add_up(read)
        counted.head_uses += _cost_uses(read)
        if spent.unpriced:
            counted.head_cost = None
            counted.why["actual_head_pct"] = _unpriced(spent)
        elif counted.head_cost is not None:
            counted.head_cost += spent.usd
            if spent.substituted:
                counted.substituted.setdefault("actual_head_pct", {}).update(spent.substituted)
        if counted.hours is not None:
            answered = _answers(head)
            times = [answer.at for answer in answered]
            counted.hours += actual_span.worked_hours(times, span)
            counted.work_uses += [spent_count.Use(answered[place].record, answered[place].message_id, answered[place].at,
                                                  answered[place].producer, seconds)
                                  for place, seconds in actual_span.worked_stretches(times, span)]
        _count_children(counted, span, spans, prices)
    return counted


def _count_children(counted: _Costs, span: WorkSpan, spans: list[WorkSpan], prices: dict) -> None:
    family = tab_records.descendants_of(span.tab)
    known = {row.tab for row in family}
    unplaced = {row.path for row in tab_records.unplaced()
                if row.tab != span.tab and row.tab not in known and _opened_in([row.path], span)}
    if unplaced:
        counted.children_cost = None
        counted.why["actual_children_pct"] = f"unplaced_records:{len(unplaced)}"
        return
    by_tab: dict[str, list[Path]] = {}
    for row in family:
        by_tab.setdefault(row.tab, []).append(row.path)
    tab_of = {path: tab for tab, paths in by_tab.items() if _opened_in(paths, span) for path in paths if path.is_file()}
    counted.missing = counted.missing or any(not row.path.is_file() for row in family)
    read = [found for found in record_cost.answers_within(list(tab_of), [(span.start, span.children_end)], prices)
            if not actual_span.is_head_time(tab_of[found.record], found.answer.at, spans)]
    spent = record_cost.add_up(read)
    counted.children_uses += _cost_uses(read)
    if spent.unpriced:
        counted.children_cost = None
        counted.why["actual_children_pct"] = _unpriced(spent)
    elif counted.children_cost is not None:
        counted.children_cost += spent.usd
        if spent.substituted:
            counted.substituted.setdefault("actual_children_pct", {}).update(spent.substituted)


def _cost_uses(read: list[record_cost.Read]) -> list[spent_count.Use]:
    return [spent_count.Use(record, str(answer.id or ""), answer.at, answer.producer, answer.cost or 0.0) for record, answer in read]


def _opened_in(records: list[Path], span: WorkSpan) -> bool:
    """Whether the tab that has the records `records` was opened in the stretch: the first time of all of them falls in it, so
    that a tab that goes on in a new conversation is not opened again."""
    held = [record for record in records if record.is_file()]
    if not all(_written_since(record, span.start) for record in held):  # one left before the stretch: the tab is older
        return False
    first = min((moment for record in held if (moment := _first_time(record)) is not None), default=None)
    return first is not None and span.start <= first < span.end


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


def _answers(records: Iterable[Path]) -> list[_Answered]:
    """The answers the records hold that have a time, each once (a resumed conversation copies lines)."""
    seen: set[str] = set()
    found: list[_Answered] = []
    for record in records:
        try:
            with record.open(encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if '"assistant"' not in line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    message = row.get("message")
                    if row.get("type") != "assistant" or not isinstance(message, dict) or message.get("id") in seen:
                        continue
                    moment = parse_time(row.get("timestamp") if isinstance(row.get("timestamp"), str) else None)
                    if moment is not None:
                        seen.add(message.get("id"))
                        found.append(_Answered(record, str(message.get("id") or ""), str(row.get("session_id") or ""), moment))
        except OSError:
            logger.info("record not read for its answers: %s", record, exc_info=True)
    return found
