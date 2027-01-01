"""A call of a door carried to the machine that keeps the book, and what that machine's door answered.

The call is not kept for later: a machine that does not give its answer is told as `deck_book_unreachable` (503, with `why`: `asleep`, `backend_stopped`, `slow`, or `error` with
the HTTP `status` it answered, and the time the machine was `last_seen`; `doors/peer_books.py` decides which) and `sent` says whether the call left (a write may then have been
made there: the caller is told to look before it writes again). An answer with an error and no body is such an `error`; one with a body is the other machine's own words and is
answered as it is. A read waits `PEER_LIST_TIMEOUT_SEC`, a write `RELAY_TIMEOUT_SEC`. A write
is not left with this machine to be sent when the other wakes: the number `add` answers could not be given, and the commands after it would not join. A machine whose version has
no door for it is told as `deck_peer_version_old` (409). What the other machine's door refuses is answered here as it answered (its status, its code and its words).

The call is written down first (`relay_store.py`), so that the other machine can ask it back before it writes (`relay_take.py`).
Used by `relay_route.py` and `relay_join.py`.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from backend._common import config as _config
from backend._common.errors import raise_error
from backend.deck.book_declaration import RemoteBook
from backend.deck.doors import deck_wake
from backend.deck.doors.peer_books import ask_peer, error_of, known_down
from backend.deck.relay import relay_store
from backend.deck.relay.relay_call import READ_METHODS, RelayCall
from backend.deck.relay.relayed_caller import OperatorWords
from backend.deck.unreachable_words import unreachable_line, what_to_do
from backend.peers.peer_call import PEER_LIST_TIMEOUT_SEC

#: The door of the other machine that takes a carried call, and the one this machine answers the ask-back at (`<path>/<relay id>`).
RELAY_PATH = "/agent-messages/deck/relay"
RELAYED_PATH = "/agent-messages/deck/relayed"
#: How long to wait for the other machine's door on a write (it is made, and the operator's words asked back, before it answers).
RELAY_TIMEOUT_SEC = 30.0
#: How long to wait for a call that may give words to a tab before it answers (a tab that sleeps is woken first).
DELIVERY_TIMEOUT_SEC = 180.0
DELIVERY_PATH_ENDINGS = ("/message", "/talks", "/talks/deliver")
#: The key a door's answer that is not an object (a list) is wrapped in on the way, since the machines' calls carry objects.
WRAPPED_VALUE = "relayed_value"


@dataclass(frozen=True, slots=True)
class RelayAnswer:
    """What the other machine's door answered: its HTTP status and its body."""

    status: int
    body: Any


def _unreachable(remote: RemoteBook, why: dict, *, read: bool, sent: bool) -> None:
    reason, last_seen, status = why["reason"], why.get("last_seen"), why.get("status")
    message = f"{unreachable_line(remote.name, remote.machine, reason, last_seen, status)}。 {what_to_do(reason, read=read, sent=sent)}"
    raise_error(503, "deck_book_unreachable", message, book=remote.name, machine=remote.machine, why=reason, last_seen=last_seen, sent=sent,
                **({"status": status} if status else {}))


def _version_old(remote: RemoteBook) -> None:
    raise_error(409, "deck_peer_version_old", f"向こうの版が古いので、 {remote.machine} の機械の帳面 {remote.name} は読み書きできません。 向こうの更新が済んでからもう一度打ち直してください",
                machine=remote.machine, book=remote.name)


def _answer_of(remote: RemoteBook, status: int, body: dict, *, read: bool) -> RelayAnswer:
    detail = body.get("detail")
    if status == 404 and not (isinstance(detail, dict) and isinstance(detail.get("code"), str)):
        _version_old(remote)
    if status >= 400 and not body:
        _unreachable(remote, error_of(status), read=read, sent=True)
    return RelayAnswer(status, body[WRAPPED_VALUE] if set(body) == {WRAPPED_VALUE} else body)


async def carry(remote: RemoteBook, call: RelayCall, caller: dict[str, Any], words: OperatorWords | None) -> RelayAnswer:
    """Carry `call` to the machine that keeps `remote` and answer what its door answered. Raises the HTTP error the caller reads."""
    peers = _config.AGENT_MESSAGE_PEERS
    if remote.machine not in peers:
        raise_error(404, "deck_unknown_machine", f"その機械はありません: {remote.machine}", machine=remote.machine, book=remote.name)
    peer = peers[remote.machine]
    writes = call.method not in READ_METHODS
    why = known_down(remote.machine)
    if why is not None:
        _unreachable(remote, why, read=not writes, sent=False)
    relay_id = uuid.uuid4().hex
    payload = call.payload(relay_id, caller, words.as_json() if words else None)
    if writes:
        try:
            relay_store.keep(relay_id, peer=remote.machine, call=payload)
        except OSError:
            raise_error(500, "deck_relay_not_kept", "渡す物を書き留められませんでした。 向こうの機械へは送っていません", machine=remote.machine, book=remote.name)
    delivers = writes and call.path.endswith(DELIVERY_PATH_ENDINGS)
    limit = DELIVERY_TIMEOUT_SEC if delivers else RELAY_TIMEOUT_SEC if writes else PEER_LIST_TIMEOUT_SEC
    reply, why = await ask_peer(remote.machine, peer, RELAY_PATH, payload, timeout=limit)
    if why is not None:
        if writes and not reply.connected:
            relay_store.forget(relay_id)
        _unreachable(remote, why, read=not writes, sent=reply.connected)
    answer = _answer_of(remote, reply.status, reply.body, read=not writes)
    if writes and answer.status < 400:
        deck_wake.changed(remote.name)
    return answer
