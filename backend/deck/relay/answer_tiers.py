"""The tiers in the answers of the doors of Deck, hidden from a tab that may not be shown them, at the one place every answer to a tab leaves by.

Each machine hides from its own tabs, whichever machine keeps the book: only the guard of the reader's machine knows what the reader has read
(`doors/tier_sight.py`). A door notes who reads (`answer_for`), and `RelayRoute` passes its answer through `hide_from_reader`. A call carried
here for a tab of the other machine is answered with the ids as they are and, under `VOUCHED_KEY`, those of this machine that lie in no
boundary (`with_vouched`), which that machine takes out again (`without_vouched`) and shows to its tab. The operator's screen has no
reader noted and is answered as it was. Used by `relay_route.py`, `relay_join.py`, `relay_take.py` and `routes/deck.py`.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from backend.deck.doors.caller import Caller
from backend.deck.doors.tier_id import SEPARATOR, split_tier_id
from backend.deck.doors.tier_mask import tiers_named, with_tiers_hidden
from backend.deck.doors.tier_sight import hidden_tiers, tiers_outside_boundaries
from backend.deck.relay.relay_send import WRAPPED_VALUE
from backend.terminal.tier import DEFAULT_TIER, TIERS_FOLDER

#: The key of the answer of a carried call that holds the tiers the answering machine vouches for.
VOUCHED_KEY = "tiers_outside_boundaries"
#: An answer with none of these bytes names no tier, and is not read again.
_MARKS_OF_A_TIER = (f"{TIERS_FOLDER}/".encode(), f"{SEPARATOR}{DEFAULT_TIER}\"".encode())
#: The headers the answer is given again when its body changes.
_HEADERS_OF_THE_BODY = frozenset({"content-length", "content-type"})


def answer_for(request: Request, reader: Caller) -> None:
    """Note that the answer of `request` is read by the tab `reader` of this machine."""
    request.state.deck_reader = reader


def without_vouched(request: Request, answer: Any) -> Any:
    """`answer` of the other machine without the tiers it vouches for, which are kept on `request`."""
    if not isinstance(answer, dict) or VOUCHED_KEY not in answer:
        return answer
    named = answer[VOUCHED_KEY]
    if isinstance(named, list):
        request.state.deck_vouched = {*_vouched(request), *(tier_id for tier_id in named if isinstance(tier_id, str))}
    return {name: value for name, value in answer.items() if name != VOUCHED_KEY}


async def with_vouched(answer: dict[str, Any], caller: Caller) -> dict[str, Any]:
    """`answer` to a tab of the other machine with the tiers of this machine in it that lie in no boundary beside it."""
    if WRAPPED_VALUE in answer:
        return answer
    vouched = await tiers_outside_boundaries(await asyncio.to_thread(tiers_named, answer, _agent_of(caller)))
    return {**answer, VOUCHED_KEY: sorted(vouched)} if vouched else answer


async def hide_from_reader(request: Request, answer: Response) -> Response:
    """`answer` with the tiers the reader of `request` may not be shown hidden; as it is when no reader is noted or it names no such tier."""
    reader = getattr(request.state, "deck_reader", None)
    raw = getattr(answer, "body", b"")
    if reader is None or not any(mark in raw for mark in _MARKS_OF_A_TIER):
        return answer
    body = await asyncio.to_thread(json.loads, raw)
    agent_id = _agent_of(reader)
    hidden = await hidden_tiers(await asyncio.to_thread(tiers_named, body, agent_id), reader, _vouched(request))
    if not hidden:
        return answer
    headers = {name: value for name, value in answer.headers.items() if name not in _HEADERS_OF_THE_BODY}
    shown = await asyncio.to_thread(with_tiers_hidden, body, agent_id, hidden)
    return await asyncio.to_thread(JSONResponse, shown, answer.status_code, headers)


def _vouched(request: Request) -> set[str]:
    return getattr(request.state, "deck_vouched", set())


def _agent_of(caller: Caller) -> str:
    parts = split_tier_id(caller.tier_id)
    return parts[0] if parts is not None else ""
