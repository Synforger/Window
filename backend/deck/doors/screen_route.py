"""The one place every answer of the screen's doors passes before it leaves. On a machine whose settings say
`deck_show_other_machines: false` the screen is told of no account but this machine's own, those its table of accounts by tier names:
the other accounts leave the outlook, their shares leave the `account_use` of each row and their names leave its `accounts`, and
`accounts_read_at`, the age of another machine's table, is null. A share of no known account stays. Only the answer changes, never the
book; a call the other machine carried here is answered whole, since its screen shows both. Used by `routes/deck_operator.py`.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Collection, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from backend._common import config as _config
from backend.deck.doors.holder_accounts import HolderAccounts
from backend.deck.relay.relay_route import RelayRoute
from backend.deck.relay.relayed_caller import relayed_caller_of

#: An answer with none of these bytes says nothing by account, and is not read again.
_MARKS_OF_AN_ACCOUNT = (b'"account', )
#: The headers the answer is given again when its body changes.
_HEADERS_OF_THE_BODY = frozenset({"content-length", "content-type"})


class ScreenRoute(RelayRoute):
    """A route of the screen's doors: what it answers, carried to the other machine or not, keeps the accounts the screen may show."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        door = super().get_route_handler()

        async def handler(request: Request) -> Response:
            answer = await door(request)
            if _config.DECK_SHOW_OTHER_MACHINES or relayed_caller_of(request) is not None:
                return answer
            raw = getattr(answer, "body", b"")
            if not any(mark in raw for mark in _MARKS_OF_AN_ACCOUNT):
                return answer
            headers = {name: value for name, value in answer.headers.items() if name not in _HEADERS_OF_THE_BODY}
            return await asyncio.to_thread(_shown, raw, answer.status_code, headers)

        return handler


def _shown(raw: bytes, status_code: int, headers: dict[str, str]) -> JSONResponse:
    own = set(HolderAccounts.read().names())
    return JSONResponse(without_other_accounts(json.loads(raw), own), status_code, headers)


def without_other_accounts(answer: Any, own: Collection[str]) -> Any:
    """`answer` of a door with what it says of an account that is not in `own` taken out, wherever it stands in it."""
    if isinstance(answer, list):
        return [without_other_accounts(entry, own) for entry in answer]
    if not isinstance(answer, dict):
        return answer
    shown = {name: without_other_accounts(value, own) for name, value in answer.items()}
    if "accounts_read_at" in shown:
        shown["accounts_read_at"] = None
    if isinstance(shown.get("account_use"), dict):
        shown["account_use"] = {kind: _of_own(shares, own) for kind, shares in shown["account_use"].items()}
    accounts = shown.get("accounts")
    if isinstance(accounts, list):      # the outlook: one entry for each account
        shown["accounts"] = _of_own(accounts, own)
    elif isinstance(accounts, dict):    # a row: the account of its head and of its child tabs
        shown["accounts"] = {side: name if name in own else None for side, name in accounts.items()}
    return shown


def _of_own(entries: list[dict[str, Any]], own: Collection[str]) -> list[dict[str, Any]]:
    """The entries that are of an account in `own`, or of no known account."""
    return [entry for entry in entries if entry.get("account") is None or entry["account"] in own]
