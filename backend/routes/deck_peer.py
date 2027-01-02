"""The doors the other machine's backend reads this machine's Deck through, for its screen (`docs/reference/deck.md`, "もう 1 台の帳面"):
"your turn" and the list, each from the books that have no boundary only (`backend/deck/doors/peer_given.py`). They answer the
configured other machine's address only (`require_peer`), read and never write, and keep nothing. The other machine's screen puts
the rows next to its own (`backend/deck/doors/peer_books.py`). They are under `/agent-messages`, the path the machines' doors share.

Two doors are about the operator's decision of a proposal on the other machine's screen (`docs/reference/deck.md`, "もう 1 台の提案を決める"): `POST decide` takes the decision
that machine carried and writes it in a book given here (`peer_take.py`), and `GET decided/<id>` answers its ask-back with what this machine wrote down when it carried a decision there
(`peers/decided_store.py`). Both answer the configured other machine's address only.

One door gives this machine's table of accounts by tier to the other machine (`GET accounts`, `doors/peer_accounts.py`): accounts by
the mark of a tier, weights and window resets, no path, label or title.

One door is about a done of a book the other machine keeps, whose row a tab of this machine took up (`docs/reference/deck.md`, "着手で見積もり、 済で実績"): `POST actuals`
counts that tab's stretches from this machine's records (`doors/actual_fill.py`) and answers numbers, reason codes and the parts by account id and day only (`doors/actual_peer.py`).

One door says whether the version of a listed repository that runs here contains a commit (`POST has-commit`, `doors/commit_probe.py`), for a check of a
row the other machine looks at or writes. The repository is named as it is when the shared list holds it, else by a hash. It reads the local clone alone.

One door is about a row of a book the other machine keeps that was made in a conversation of this machine: `POST request-words` says whether this machine knows the tab,
and which part of the row's request the operator said there up to a time (`doors/request_check.py`). The answer holds nothing that was not in the question.

Two doors are about a book of this machine that the other machine declares as kept here (`peer:<this machine>`, `docs/reference/deck.md`, "もう 1 台に在る帳面"): `POST relay` takes a call of a
door of the tabs or of the screen that the other machine carried, and runs this machine's own door for it with the carried caller (`deck/relay/relay_take.py`), and `GET relayed/<id>` answers
its ask-back with what this machine wrote down when it carried a call there (`deck/relay/relay_store.py`). Both answer the configured other machine's address only.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from backend._common import config as _config
from backend._common.commit_name import COMMIT_NAME_PATTERN
from backend._common.errors import raise_error
from backend.deck.doors import actual_fill, change_notice, commit_probe, peer_accounts, peer_given, peer_take, request_check
from backend.deck.doors.actual_peer import ACTUALS_PATH, GIVEN, KNOWS_ROWS, request_of
from backend.deck.doors.agent_names import agent_names, machine_display_name
from backend.deck.doors.peer_books import PEER_ITEMS_PATH, PEER_YOUR_TURN_PATH
from backend.deck.doors.peer_carry import PEER_DECIDE_PATH, PEER_DECIDED_PATH
from backend.deck.doors.peer_commit import PEER_HAS_COMMIT_PATH
from backend.deck.relay import relay_take
from backend.deck.relay.relay_send import RELAY_PATH, RELAYED_PATH
from backend.deck.rules.peer_commit_rules import is_hashed_question
from backend.routes.agent_messages import require_peer

router = APIRouter()


@router.get(PEER_YOUR_TURN_PATH)
async def get_peer_your_turn(request: Request) -> dict:
    """The rows that wait for the operator and the answered ones, of the books kept outside every boundary."""
    require_peer(request)
    return {"ok": True, "machine": _config.MACHINE_NAME, "machine_display_name": machine_display_name(), "agents": agent_names(), **await asyncio.to_thread(peer_given.your_turn)}


@router.get(PEER_ITEMS_PATH)
async def get_peer_items(request: Request) -> dict:
    """Every row of the books kept outside every boundary, as `GET /deck/operator/items` gives them."""
    require_peer(request)
    return {"ok": True, "machine": _config.MACHINE_NAME, "machine_display_name": machine_display_name(), "agents": agent_names(), **await asyncio.to_thread(peer_given.items)}


@router.post(change_notice.PEER_PATH)
async def post_peer_change_notice(request: Request, body: dict = Body(...)) -> dict:
    """The other machine tells a note (`id`, `title`, `what`, `do`, and when, to whom and until when it is told): it is kept, and one told `now` goes to the tabs of this
    machine whose claude is running; the others read it when they start (`tabs deck mine`). The same note is not told twice (its `id`). The machine is asked back first."""
    machine, peer = require_peer(request)
    try:
        told = await change_notice.take(machine, peer, body)
    except ValueError as error:
        raise_error(400, "deck_change_notice_invalid", str(error))
    return {"ok": True, "machine": _config.MACHINE_NAME, "told": told}


@router.get(change_notice.PEER_PATH + "/{note_id}")
async def get_peer_change_notice(request: Request, note_id: str) -> dict:
    """The note `note_id` as this machine knows it, for the calling machine to ask back before it tells its tabs a note that came from here."""
    require_peer(request)
    note = await asyncio.to_thread(change_notice.answer_for, note_id)
    if note is None:
        raise_error(404, "deck_change_notice_unknown", "その知らせは出していません")
    return note


@router.post(PEER_DECIDE_PATH)
async def post_peer_decide(request: Request, body: dict = Body(...)) -> dict:
    """The operator's decision of a proposal (or a row of no proposal) of a book given here, carried from the other machine's screen: written here as the operator who used that screen."""
    machine, peer = require_peer(request)
    return {**await peer_take.take(machine, peer, body), "machine": _config.MACHINE_NAME}


@router.get(PEER_DECIDED_PATH + "/{decision_id}")
async def get_peer_decided(request: Request, decision_id: str) -> dict:
    """What this machine wrote down when it carried the decision `decision_id` to the calling machine, for that machine to ask back before it writes anything."""
    machine, _ = require_peer(request)
    row = peer_take.answer_for(machine, decision_id)
    if row is None:
        raise_error(404, "deck_peer_decision_unknown", "その決めは運んでいません")
    return row


@router.post(RELAY_PATH)
async def post_peer_relay(request: Request, body: dict = Body(...)) -> JSONResponse:
    """A call of a door of Deck (the tabs' or the screen's) for a book of this machine, carried from the other machine: run by this machine's own door with the carried caller, answered as that door answered."""
    machine, peer = require_peer(request)
    return await relay_take.take(request.app, machine, peer, body)


@router.get(RELAYED_PATH + "/{relay_id}")
async def get_peer_relayed(request: Request, relay_id: str) -> dict:
    """What this machine wrote down when it carried the call `relay_id` to the calling machine, for that machine to ask back before it writes anything."""
    machine, _ = require_peer(request)
    row = relay_take.answer_for(machine, relay_id)
    if row is None:
        raise_error(404, "deck_relay_unknown", "その呼びは運んでいません")
    return row


@router.get(peer_accounts.PEER_ACCOUNTS_PATH)
async def get_peer_accounts(request: Request) -> dict:
    """This machine's table of accounts by tier mark, what makes 1% of each account's window and when each resets."""
    require_peer(request)
    return {"ok": True, "machine": _config.MACHINE_NAME, **(await asyncio.to_thread(peer_accounts.given)).as_json()}


@router.post(request_check.REQUEST_WORDS_PATH)
async def post_peer_request_words(request: Request, body: dict = Body(...)) -> dict:
    """Whether this machine knows the tab `tab`, and the part of `text` the operator said in its conversations no later than `at`."""
    require_peer(request)
    tab, at, text = (body.get(name) for name in ("tab", "at", "text"))
    if not all(isinstance(value, str) and value.strip() for value in (tab, at, text)):
        raise_error(400, "deck_request_words_invalid", "tab・at・text の 3 つが要ります")
    known, found = await asyncio.to_thread(request_check.said_here, tab, at, text)
    return {"ok": True, "known": known, "found": found}


@router.post(PEER_HAS_COMMIT_PATH)
async def post_peer_has_commit(request: Request, body: dict = Body(...)) -> dict:
    """Whether the version of a repository that runs on this machine contains `commit`: `repo` names one of the shared list, or `nonce` and `repo_hash` stand
    for one of either list."""
    require_peer(request)
    repo, nonce, repo_hash, commit = (body.get(name) for name in ("repo", "nonce", "repo_hash", "commit"))
    named = isinstance(repo, str) and bool(repo)
    if not ((named or is_hashed_question(nonce, repo_hash)) and isinstance(commit, str) and COMMIT_NAME_PATTERN.match(commit)):
        raise_error(400, "deck_has_commit_invalid", "repo (か nonce と repo_hash) と commit (7〜40 桁の 16 進) が要ります")
    asked = (commit_probe.answer, repo, commit) if named else (commit_probe.answer_hashed, nonce, repo_hash, commit)
    return {"ok": True, **await asyncio.to_thread(*asked)}


@router.post(ACTUALS_PATH)
async def post_peer_actuals(request: Request, body: dict = Body(...)) -> dict:
    """What the records of this machine give for stretches of its tabs, for a done the other machine is making."""
    require_peer(request)
    asked = request_of(body)
    counted = await asyncio.to_thread(actual_fill.count_here, asked.spans, asked.holder, of_row=asked.of_row, given=False)
    answer = {"ok": True, KNOWS_ROWS: True, **counted.as_json()}
    if asked.given:  # apart: the side that asks takes the row's share of the values above, and none of these
        answer[GIVEN] = (await asyncio.to_thread(actual_fill.count_here, [], asked.holder, of_row=asked.of_row)).as_json()
    return answer
