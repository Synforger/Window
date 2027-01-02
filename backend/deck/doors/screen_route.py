"""The one place every answer of the screen's doors passes before it leaves. On a machine whose settings say
`deck_show_other_machines: false` the screen is told of no account but this machine's own, those its table of accounts by tier names,
and of no other machine as a writer. The other accounts leave the outlook, their shares leave the `account_use` of each row and their
names leave its `accounts`, and `accounts_read_at`, the age of another machine's table, is null. A share of no known account stays.
A row some shares left names in `hidden_pct` the % fields that hold a number of another account: the fields keep their values, so that
nothing the screen works out from them moves, and the screen does not draw them. In the record of a row the lines of those fields are
left out, a tab of another machine is an empty writer (the screen says "tab"; the record keeps no tier to name it by), its operator is
the operator, and a holder's name loses its machine. Only the answer changes, never the book; a call the other machine carried here is
answered whole, since its screen shows both.

An answer is read again from its JSON here, but for the one a door makes with `answer_for_screen` (the list of this machine's books,
several megabytes): there the accounts are taken out before the JSON is written, so that it is written once, and only of the answer,
its books and their rows, the places of that list that say anything by account (the tests pin every field a row has, so that a new one
is looked at here). Used by `routes/deck_operator.py`.
"""
from __future__ import annotations

import asyncio
import functools
import json
from collections.abc import Callable, Collection, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from backend._common import config as _config
from backend.deck.doors.holder_accounts import HolderAccounts
from backend.deck.doors.notice_relay.notice_route import remote_tab_of, remote_tier_of
from backend.deck.relay.relay_route import RelayRoute
from backend.deck.relay.relayed_caller import relayed_caller_of
from backend.deck.rules.spent_part import SIDES
from backend.deck.vocabulary import OPERATOR

#: An answer with none of these bytes says nothing by account and names no writer, and is not read again.
_MARKS_TO_READ = (b'"account', b'"writer_id"')
#: The headers the answer is given again when its body changes.
_HEADERS_OF_THE_BODY = frozenset({"content-length", "content-type"})
#: The key of a row that names the % fields the screen does not draw.
HIDDEN_PCT = "hidden_pct"
#: The fields of a row that hold the name of who holds it, who owns it, whom it waits for or talks with.
_WHO_FIELDS = frozenset({"assignee", "owner", "waiting_on", "counterpart_tab"})
#: (the head of a % field's name, the list of `account_use` that says what its number is made of)
_PCT_FIELDS = (("estimate", "estimate"), ("actual", "spent"))


class ShownAnswer(Response):
    """An answer its door already made into what the screen may show: the route does not read it again."""

    media_type = "application/json"


class ScreenRoute(RelayRoute):
    """A route of the screen's doors: what it answers, carried to the other machine or not, keeps to what the screen may show."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        door = super().get_route_handler()

        async def handler(request: Request) -> Response:
            answer = await door(request)
            if isinstance(answer, ShownAnswer) or _is_answered_whole(request):
                return answer
            raw = getattr(answer, "body", b"")
            if not any(mark in raw for mark in _MARKS_TO_READ):
                return answer
            headers = {name: value for name, value in answer.headers.items() if name not in _HEADERS_OF_THE_BODY}
            return await asyncio.to_thread(_shown, raw, answer.status_code, headers)

        return handler


def answer_for_screen(request: Request, answer: dict[str, Any], written: Callable[[dict[str, Any]], bytes]) -> ShownAnswer:
    """`answer`, the list of the screen (`books`, each with its rows in `items`), as the response the screen gets, its JSON made
    by `written` of what the screen may show. `answer` is not changed: parts of it are kept between reads."""
    if not _is_answered_whole(request):
        answer = _list_shown(answer, set(HolderAccounts.read().names()))
    return ShownAnswer(written(answer))


def _is_answered_whole(request: Request) -> bool:
    """Whether the answer keeps every account: this screen shows the other machine, or that machine carried the call here."""
    return _config.DECK_SHOW_OTHER_MACHINES or relayed_caller_of(request) is not None


def _list_shown(answer: dict[str, Any], own: Collection[str]) -> dict[str, Any]:
    """The list `answer` with what `_without_others` takes out gone from each row, each book and the answer, the inner ones
    first, as the parser of `without_other_accounts` closes them. What a row holds deeper is not looked into."""
    books = [_part_shown({**book, "items": [_part_shown(row, own) for row in book["items"]]}, own) for book in answer["books"]]
    return _part_shown({**answer, "books": books}, own)


def _part_shown(part: dict[str, Any], own: Collection[str]) -> dict[str, Any]:
    """`part` itself when `_without_others` takes nothing from it, else a changed copy: most rows lose nothing and are not
    made a second time."""
    shown = _without_others(dict(part), own)
    return part if shown == part else shown


def _shown(raw: bytes, status_code: int, headers: dict[str, str]) -> JSONResponse:
    shown = without_other_accounts(raw, set(HolderAccounts.read().names()))
    if isinstance(shown, dict) and "work_log" in shown:      # the record of a row
        shown = without_other_machines(shown, tuple(_config.AGENT_MESSAGE_PEERS))
    return JSONResponse(shown, status_code, headers)


def without_other_accounts(raw: bytes | str, own: Collection[str]) -> Any:
    """The answer of a door, read from its JSON `raw`, with what it says of an account that is not in `own` taken out, wherever it
    stands in it. Each object is changed as the parser closes it, so that an answer of the whole book is not walked a second time."""
    return json.loads(raw, object_hook=functools.partial(_without_others, own=own))


def _without_others(shown: dict[str, Any], own: Collection[str]) -> dict[str, Any]:
    """One object of an answer, what it holds already done, without what it says of an account that is not in `own`."""
    if "accounts_read_at" in shown:
        shown["accounts_read_at"] = None
    use = shown.get("account_use")
    if isinstance(use, dict):
        shown["account_use"] = {kind: _of_own(shares, own) for kind, shares in use.items()}
        if hidden := _hidden_fields(use, own):
            shown[HIDDEN_PCT] = hidden
    accounts = shown.get("accounts")
    if isinstance(accounts, list):      # the outlook: one entry for each account
        shown["accounts"] = _of_own(accounts, own)
    elif isinstance(accounts, dict):    # a row: the account of its head and of its child tabs
        shown["accounts"] = {side: name if name in own else None for side, name in accounts.items()}
    return shown


def _is_own(entry: dict[str, Any], own: Collection[str]) -> bool:
    """Whether the entry is of an account in `own`, or of no known account."""
    return entry.get("account") is None or entry["account"] in own


def _of_own(entries: list[dict[str, Any]], own: Collection[str]) -> list[dict[str, Any]]:
    return [entry for entry in entries if _is_own(entry, own)]


def _hidden_fields(use: dict[str, list[dict[str, Any]]], own: Collection[str]) -> list[str]:
    """The % fields that hold a number of another account: a field says the whole of one side, so one such share hides it."""
    return [f"{field}_{side}_pct" for field, kind in _PCT_FIELDS for side in SIDES
            if any(share["side"] == side and not _is_own(share, own) for share in use.get(kind, []))]


def without_other_machines(record: dict[str, Any], machines: Collection[str]) -> dict[str, Any]:
    """The record of a row with no writer of one of `machines` named and without the lines of its `hidden_pct` fields."""
    hidden = frozenset(record.get(HIDDEN_PCT, ()))
    events = [shown for event in record["events"] if (shown := _shown_event(event, machines, hidden)) is not None]
    notes = [{**note, "writer_id": _shown_writer(note["writer_id"], machines)} for note in record["notes"]]
    return {**record, "events": events, "notes": notes}


def _shown_event(event: dict[str, Any], machines: Collection[str], hidden: Collection[str]) -> dict[str, Any] | None:
    """A line of the record as the screen reads it, or None for a line whose every change was of a hidden field."""
    payload = {name: _shown_change(change, machines) if name in _WHO_FIELDS else change
               for name, change in event["payload"].items() if name not in hidden}
    emptied = len(payload) < len(event["payload"]) and not any(isinstance(value, dict) and "to" in value for value in payload.values())
    if emptied:
        return None
    return {**event, "writer_id": _shown_writer(event["writer_id"], machines), "payload": payload}


def _shown_writer(writer: str, machines: Collection[str]) -> str:
    """The operator for the operator at any screen, nothing for a tab of another machine, else the writer."""
    if writer.startswith(f"{OPERATOR}@"):
        return OPERATOR
    return "" if remote_tab_of(writer, machines) is not None else writer


def _shown_change(change: Any, machines: Collection[str]) -> Any:
    """`{from, to}` of a field that holds a name, each name of another machine without its machine."""
    if not isinstance(change, dict):
        return change

    def bare(name: Any) -> Any:
        found = (remote_tier_of(name, machines) or remote_tab_of(name, machines)) if isinstance(name, str) else None
        return name if found is None else found[1]

    return {end: bare(name) for end, name in change.items()}
