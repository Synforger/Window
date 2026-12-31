"""The sending end of a notice that goes to a tab of the other machine, and the answer to that machine's ask-back.

The notice is kept in the book first (`pending_notices`, `doors/notice_sender.py`); this machine calls the other machine's door (`PEER_NOTICE_PATH`) with the kind, the row, the
detail and the tab (or the tier, for which that machine picks its own tab), and the other machine delivers it as the same envelope a tab of this machine gets. The call has no
id of its own: the other machine makes it from this machine's name, the book and the kept line's id, so a call sent again (the answer was lost, or the machine was down for a while) is
delivered once. Before it delivers, that machine asks back `GET <PEER_NOTICE_SENT_PATH>/<book>/<line id>`, answered here from the kept line (`answer_for`), so that a notice nobody here kept is not typed into
a tab under the client's own opening line. A machine that does not answer leaves the notice owed, and the patrol sends it again. What a notice says of the rows
it waited for is read as it is sent, so it is no part of the kept detail: it goes beside it (`closed`) and is given to the ask-back while the call is on its way.
When a message check of either machine does not pass the notice with it, the notice is carried once more without it. Used by `doors/notice_sender.py` and `routes/deck_peer_notices.py`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Sequence

from backend._common import config as _config
from backend.deck.doors import peer_given
from backend.deck.doors.notice_relay.notice_route import NoticeRoute
from backend.deck.pending_notice import PendingNotice
from backend.deck.rules.closed_words import ClosedWords
from backend.deck.service import pending_notice_service
from backend.peers import peer_health
from backend.peers.peer_call import PeerReply, call_peer
from backend.routes.agent_messages import UNCONFIRMED_CODE, judge

logger = logging.getLogger(__name__)

#: The door of the other machine that takes a notice, and the one this machine answers the ask-back at (`<path>/<book>/<line id>`).
PEER_NOTICE_PATH = "/agent-messages/deck/notice"
PEER_NOTICE_SENT_PATH = "/agent-messages/deck/notice-sent"
#: How long to wait for the other machine to deliver a notice (it may wake the tab and asks this machine back first).
PEER_NOTICE_TIMEOUT_SEC = 120.0
#: What the other machine answers when it has no tab for the notice (`notice_take.py`).
NO_TAB_CODE = "deck_notice_no_tab"
#: What the other machine answers while the account hold keeps the tab asleep (`notice_take.py`).
HELD_CODE = "deck_notice_held"
#: The statuses of the proxy in front of a backend that is not there (with no code of the backend's own).
_PROXY_STATUSES = (502, 503, 504)
#: What the other machine answers when its message check refuses the text or could not run, or when it does not take the notice with these words (too many).
_CHECK_CODES = ("agent_message_refused", "agent_message_check_failed", "deck_notice_bad")
#: The refusals no later try gets past, each with what the record of the row says of it: a notice refused so is finished after one call.
NEVER_WORDS = {"agent_message_peer_not_allowed": "届け先のタブの口座が、この機械と連絡できない設定"}
#: The `closed` of the calls on their way, by `(book, line id)`, for the ask-back of the other machine.
_on_the_way: dict[tuple[str, int], list[dict[str, object]]] = {}


class Carried(StrEnum):
    """How a try to carry a notice ended: `DELIVERED` (taken, or typed and not confirmed: owed no more), `NO_TAB` (the other machine has no tab for what was named: owed, and the sender decides where else it goes), `HELD` (the tab may not run now: owed, not counted), `FAILED` (refused or not understood: owed, counted), `NEVER` (refused for good: owed no more), `UNREACHABLE` (no answer: owed, and the
    machine is not called again in the same pass)."""

    DELIVERED = "delivered"
    NO_TAB = "no_tab"
    HELD = "held"
    FAILED = "failed"
    NEVER = "never"
    UNREACHABLE = "unreachable"


@dataclass(frozen=True, slots=True)
class Carry:
    """What a try to carry a notice came to: `why` says why it was not delivered, as the status and the code of the reply and never its words (they may
    name a tier); `words` says what a `NEVER` one means, in the operator's language; `tab` is the tab of the other machine that took it, when that machine says; `by_check` says that a message check of either machine did not
    pass the text."""

    outcome: Carried
    why: str = ""
    tab: str | None = None
    by_check: bool = False
    words: str = ""


def _payload(book: str, pending: PendingNotice, route: NoticeRoute, closed: list[dict[str, object]]) -> dict:
    notice = pending.notice
    return {"book": book, "notice": pending.id, "kind": notice.kind.value, "item": notice.item_id, "detail": notice.detail,
            "tab": route.tab, "tier": route.tier, **({"closed": closed} if closed else {})}


def _code_of(reply: PeerReply) -> str | None:
    detail = reply.body.get("detail")
    return detail.get("code") if isinstance(detail, dict) and isinstance(detail.get("code"), str) else None


async def carry(book: str, pending: PendingNotice, route: NoticeRoute, text: str, *, closed: Sequence[ClosedWords] = (),
                text_with_closed: str = "") -> Carry:
    """Carry the owed notice `pending` of `book` to `route.machine`; `text` is what the other machine will type, judged by this machine's message check as a
    message to that machine is. With `closed`, what it says of the rows it waited for, `text_with_closed` is what will be typed; when a check does not pass
    that, `text` is carried instead. Either way it is one try."""
    if closed:
        carried = await _carry_once(book, pending, route, text_with_closed, [one.as_json() for one in closed])
        if not carried.by_check:
            return carried
        logger.info("deck notice carried again without the words of the rows it waited for book=%s notice=%s", book, pending.id)
    return await _carry_once(book, pending, route, text, [])


async def _carry_once(book: str, pending: PendingNotice, route: NoticeRoute, text: str, closed: list[dict[str, object]]) -> Carry:
    machine = route.machine or ""
    peer = _config.AGENT_MESSAGE_PEERS[machine]
    try:
        if _config.AGENT_MESSAGE_CHECK:
            name = f"{machine}:{route.tab or route.tier}"
            await judge(name, text, name)
    except Exception as error:  # noqa: BLE001 (a refused or failed check keeps the notice owed, as a failed send does)
        logger.warning("deck notice to %s not carried, the message check stopped it: %s", machine, error)
        return Carry(Carried.FAILED, "message_check", by_check=True)
    _on_the_way[book, pending.id] = closed
    try:
        reply = await call_peer(machine, peer, PEER_NOTICE_PATH, _payload(book, pending, route, closed), timeout=PEER_NOTICE_TIMEOUT_SEC)
    finally:
        _on_the_way.pop((book, pending.id), None)
    if reply.status is None or (reply.status in _PROXY_STATUSES and _code_of(reply) is None):
        await peer_health.record_reply(machine, peer, reply)
        return Carry(Carried.UNREACHABLE, "no_answer")
    if reply.status == 200:
        await peer_health.record_reply(machine, peer, reply)
        to = reply.body.get("to")
        return Carry(Carried.DELIVERED, tab=to if isinstance(to, str) else None)
    # typed in the tab and not confirmed: the other machine counts it delivered, and so does this one (a second copy would be read twice)
    code = _code_of(reply)
    if code == UNCONFIRMED_CODE:
        return Carry(Carried.DELIVERED)
    outcome = {NO_TAB_CODE: Carried.NO_TAB, HELD_CODE: Carried.HELD, **dict.fromkeys(NEVER_WORDS, Carried.NEVER)}.get(code or "", Carried.FAILED)
    words = NEVER_WORDS.get(code or "", "")
    return Carry(outcome, f"{reply.status} {code or 'no_code'}", by_check=code in _CHECK_CODES, words=words)


def answer_for(book: str, notice_id: int) -> dict[str, object] | None:
    """What this machine kept for the line `notice_id` of `book`, for the other machine to ask back (None: no such book given to the other machine, or no such line)."""
    given = next(((declaration, database) for declaration, database in peer_given.given_books() if declaration.name == book), None)
    if given is None:
        return None
    pending = pending_notice_service.get_notice(given[1], notice_id)
    if pending is None:
        return None
    closed = _on_the_way.get((book, notice_id))
    return {"kind": pending.notice.kind.value, "item": pending.notice.item_id, "detail": pending.notice.detail, "to": pending.notice.to,
            **({"closed": closed} if closed else {})}
