"""The calls a talk needs between the two machines: the words of the operator given to a tab of the other machine (or a look whether it has one), and
the answer handed to the machine that keeps the book. Both go as calls of the screen of this machine (`relay_send.py`), so the other machine asks back
whether this one carried them before it does anything. The words of a call are judged by the caller before it is carried.

Used by `doors/talk_sending.py`, `doors/talk_replies.py`, `doors/row_conversation.py`, `relay/remote_conversation.py` and `relay/relay_take.py`.
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException

from backend._common import config as _config
from backend._common.errors import raise_error
from backend.deck.book_declaration import RemoteBook
from backend.deck.relay.relay_call import RelayCall
from backend.deck.relay.relay_send import carry
from backend.deck.talk import TalkState

_DELIVER_PATH = re.compile(r"/deck/operator/items/(?P<book>[^/]+)/\d+/talks/deliver")
#: The codes of a machine that does not answer a delivery, and of one that has no tab to give words to.
TAB_UNREACHABLE = "deck_tab_unreachable"
NO_TAB = "deck_no_conversation"


class Unreachable(Exception):
    """The machine that keeps the book did not answer."""


def is_delivery(call: dict[str, Any]) -> bool:
    """Whether a carried call is the one that gives words to a tab of the machine it is carried to."""
    found = _DELIVER_PATH.fullmatch(call["path"])
    return call["method"] == "POST" and found is not None and found["book"] == call["book"]


def code_of(error: HTTPException) -> str | None:
    return error.detail.get("code") if isinstance(error.detail, dict) else None


async def _call(remote: RemoteBook, path: str, body: dict[str, Any]) -> dict[str, Any]:
    screen = {"tab": None, "tier": None, "machine": _config.MACHINE_NAME}
    answer = await carry(remote, RelayCall(remote.name, "POST", path, {}, body), screen, None)
    found = answer.body if isinstance(answer.body, dict) else {}
    if answer.status >= 400:
        raise HTTPException(answer.status, found.get("detail", ""))
    return found


async def deliver(remote: RemoteBook, item_id: int, body: dict[str, Any]) -> dict[str, Any]:
    """Call the delivery door of `remote.machine` for a row of `remote`. A machine that does not answer is 503 `deck_tab_unreachable`."""
    try:
        return await _call(remote, f"/deck/operator/items/{remote.name}/{item_id}/talks/deliver", body)
    except HTTPException as error:
        if code_of(error) != "deck_book_unreachable":
            raise
        params = error.detail.get("params") or {}
        raise_error(503, TAB_UNREACHABLE, f"相手のタブが居る {remote.machine} の機械に届きません。 しばらくしてから、 もう一度送ってください",
                    machine=remote.machine, why=params.get("why"), last_seen=params.get("last_seen"), sent=params.get("sent", False))


async def has_tab(remote: RemoteBook, item_id: int, tab: str) -> bool:
    """Whether `tab` is still a tab of `remote.machine`, asked of that machine."""
    try:
        await deliver(remote, item_id, {"tab": tab, "tiers": [], "title": "", "words": None, "talk": None, "place": False, "fallback": False, "send": False})
    except HTTPException as error:
        if code_of(error) == NO_TAB:
            return False
        raise
    return True


async def reply(remote: RemoteBook, item_id: int, talk_id: int, state: TalkState, text: str | None) -> None:
    """Hand the outcome of a talk to the machine that keeps `remote`. Raises `Unreachable` when it does not answer."""
    try:
        await _call(remote, f"/deck/operator/items/{remote.name}/{item_id}/talks/{talk_id}/reply", {"state": state.value, "reply": text})
    except HTTPException as error:
        if code_of(error) == "deck_book_unreachable":
            raise Unreachable(remote.machine) from None
        raise
