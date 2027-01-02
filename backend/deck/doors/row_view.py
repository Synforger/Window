"""A row, a line, an amount and a line of the record as the JSON the doors answer (the shapes of `contracts/schema/http-endpoints.yaml`):
enums as their words, dates as the text they are kept as. Pure. Used by every door that answers a row.
"""
from __future__ import annotations

import json
from datetime import date
from enum import Enum
from typing import Any, Sequence

from backend.deck.doors.holder_accounts import HolderAccounts
from backend.deck.doors.tier_id import split_tier_id
from backend.deck.event import Event
from backend.deck.item import FIELD_NAMES, Item
from backend.deck.link import Link
from backend.deck.rules.due_follows import EVENT_KIND, OPERATOR_FOLLOW, Follow, parse_follow
from backend.deck.rules.guest_log import is_guest_line
from backend.deck.rules.hold_reason import shown_hold_reason
from backend.deck.rules.question_rules import is_answered
from backend.deck.rules.row_story import now_line
from backend.deck.rules.totals import Amounts, Totals
from backend.deck.rules.why_of import why_of
from backend.deck.rules.work_log import LogEntry
from backend.deck.vocabulary import Level, Mark


def row_json(book: str, item: Item, labels: Sequence[str] = (), marks: Sequence[Mark] = (), rank: int | None = None,
             done_at: str | None = None, *, today: date | None = None, waits_on_line: bool = False,
             holder_accounts: HolderAccounts | None = None) -> dict[str, Any]:
    """The row with every field, and the book, labels, marks, place in the one order and the time the record moved it into done. `hold_reason` is given only
    while the row is held back on `today` (the day of this machine when left out); `waits_on_line` says that a `depends` line of the row is not met.
    `holder_accounts` is the table of accounts by tier for a caller that says many rows (read here when left out). Of a question that has its answer
    only the answer is given: what it offered is read from the history of the questions."""
    values: dict[str, Any] = {name: getattr(item, name) for name in FIELD_NAMES}
    for name, value in values.items():
        if isinstance(value, Enum):
            values[name] = value.value
    values["hold_reason"] = shown_hold_reason(item, today or date.today(), waits_on_line=waits_on_line)
    values["now_line"] = now_line(item, hold_reason=values["hold_reason"])
    values["candidates"] = list(item.candidates)
    values["outcomes"] = list(item.outcomes)
    values["look_at"] = list(item.look_at)
    for name in ("estimate_read", "estimate_basis"):
        values[name] = None if values[name] is None else json.loads(values[name])
    if is_answered(item):
        values.update(recommendation=None, conclusion=None, since_last=None, now_state=None, candidates=[], outcomes=[])
    if item.level is Level.TASK:
        values["accounts"] = accounts_json(item.assignee, holder_accounts)
    return {**values, "book": book, "labels": list(labels), "marks": [mark.value for mark in marks], "rank": rank,
            "done_at": done_at}


def accounts_json(assignee: str | None, holder_accounts: HolderAccounts | None = None) -> dict[str, str | None]:
    """The accounts the tier `assignee` works on: its tab's (`head`) and its child tabs' (`child`); both null when no tier holds the row."""
    if assignee is None or split_tier_id(assignee) is None:
        return {"head": None, "child": None}
    head, child = (holder_accounts or HolderAccounts.read()).of(assignee)
    return {"head": head, "child": child}


def why_json(item: Item, by_id: dict[int | None, Item], *, company_book: bool) -> dict[str, Any]:
    """The why of the row as shown (`rules/why_of.py`): its origin, purpose and whom it is for, taken from the row above for a task or a request that holds none (`from_above` names which)."""
    above: list[Item] = []
    parent_id = item.parent_id
    while parent_id is not None and parent_id in by_id and len(above) < len(by_id):
        above.append(by_id[parent_id])
        parent_id = by_id[parent_id].parent_id
    why = why_of(item, above, company_book=company_book)
    return {"origin": why.origin, "purpose": why.purpose, "for_whom": why.for_whom, "from_above": list(why.from_above),
            "for_whom_is_operator": why.for_whom_is_operator}


def follow_json(item: Item, by_id: dict[int | None, Item], event_titles: dict[str, str]) -> dict[str, Any] | None:
    """What the due day of the row is fitted to, as the screens show it: `{kind, target, title}` (`title` is the title of the row or the event the day follows, None for the operator's word or a target that is gone); None for a due day that is only an estimate."""
    found = parse_follow(item.due_follows)
    if not isinstance(found, Follow):
        return None
    if found.kind == EVENT_KIND:
        title = event_titles.get(found.target)
    elif found.kind == OPERATOR_FOLLOW:
        title = None
    else:
        row = by_id.get(int(found.target))
        title = row.title if row is not None else None
    return {"kind": found.kind, "target": found.target or None, "title": title}


def amounts_json(amounts: Amounts | None) -> dict[str, float] | None:
    return None if amounts is None else {"head_pct": amounts.head_pct, "children_pct": amounts.children_pct, "hours": amounts.hours}


def totals_json(totals: Totals) -> dict[str, Any]:
    return {"estimate": amounts_json(totals.estimate), "actual": amounts_json(totals.actual)}


def link_json(link: Link) -> dict[str, Any]:
    return {"id": link.id, "kind": link.kind.value, "item_id": link.item_id, "other_id": link.other_id,
            "external_db": link.external_db}


def event_json(event: Event) -> dict[str, Any]:
    return {"id": event.id, "at": event.at, "writer_kind": event.writer_kind.value, "writer_id": event.writer_id,
            "kind": event.kind.value, "payload": event.payload}


def note_json(event: Event) -> dict[str, Any]:
    """An entry of the work done on a row, as the record gives it (a `logged` line): when, who wrote it, what happened, what was decided, the next step.
    For an entry of a tab that does not hold the row, who wrote it is the writer's tier and `guest` is true."""
    guest = is_guest_line(event)
    return {"at": event.at, "writer_id": event.payload.get("by_tier") if guest else event.writer_id, "what": event.payload.get("what"),
            "decided": event.payload.get("decided"), "next": event.payload.get("next"), **({"guest": True} if guest else {})}


def log_entry_json(entry: LogEntry) -> dict[str, Any]:
    """An entry of a row's `log.md` as the record gives it (`work_log`)."""
    return {"at": entry.at, "what": entry.what, "decided": entry.decided, "next": entry.next, "body": entry.body}
