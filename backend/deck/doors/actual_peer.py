"""The count of a done's stretches asked of the machine of the tab that took the row up (`docs/reference/deck.md`,
"着手で見積もり、 済で実績"). A row of a book kept here can be taken up by a tab of the other machine
(`<machine>:<tab id>`), whose conversation records, price table and yardstick are there: that machine counts
(`routes/deck_peer.py`) and answers numbers, reason codes and the parts by account id and day, nothing of a record.

The share of each stretch that is the row's is put on here, by the side that asks: the stretches of one share are asked for
together and what comes back is taken by it, so that a machine of the version before, which knows no share, counts as it did.
The row is named beside them (and every stretch of it on that machine), which that version does not read. The first of them
asks for the child tabs opened for the row as well, which come back apart, since no share is taken of them.

Writes the body that goes out and reads the one that comes in. Used by `doors/actual_fill.py` (from the worker thread a
done runs in) and `routes/deck_peer.py`.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import NamedTuple

from backend._common import config as _config
from backend._common.errors import raise_error
from backend.deck.rules.actual_counted import ActualCounted
from backend.deck.rules.actual_span import WorkSpan
from backend.deck.rules.dates import parse_time
from backend.peers.peer_call import PeerReply, call_peer

ACTUALS_PATH = "/agent-messages/deck/actuals"
#: The key of an answer that says the machine reads the row a body names
KNOWS_ROWS = "knows_rows"
#: The key an answer keeps what the child tabs opened for the row used in
GIVEN = "given"
#: Less than the 30 seconds a done carried from the other machine waits for this one (`relay/relay_send.py`).
ACTUALS_TIMEOUT_SEC = 20.0


def unreachable(machine: str) -> ActualCounted:
    """The count of a machine that does not answer."""
    return ActualCounted(blocked=f"machine_unreachable:{machine}")


def ask(machine: str, spans: list[WorkSpan], holder: str | None) -> ActualCounted:
    """What `machine` counts for the stretches `spans` of its tabs, each by the row's share of it, for a row the tier `holder`
    holds. A machine that does not give it is a `blocked` count that names it. Blocking, and not for a thread that runs an
    event loop."""
    peer = _config.AGENT_MESSAGE_PEERS.get(machine)
    if peer is None:
        return unreachable(machine)
    shares: dict[float, list[WorkSpan]] = {}
    for span in spans:
        shares.setdefault(span.share, []).append(span)
    row = spans[0].row
    named = {"row": row, "row_spans": [_wire(span) for span in spans]} if row else {}
    asked = [(share, {"holder": holder, "spans": [_wire(span) for span in mine], **named}) for share, mine in shares.items()]
    if row:
        asked[0][1]["count_given"] = True

    async def call_each() -> list[PeerReply]:
        # one at a time, and no further past one that gives nothing: a machine that does not answer is waited for once
        replies = []
        for _, body in asked:
            replies.append(await call_peer(machine, peer, ACTUALS_PATH, body, timeout=ACTUALS_TIMEOUT_SEC))
            if replies[-1].status != 200:
                break
        return replies

    replies = asyncio.run(call_each())
    total = ActualCounted()
    for (share, _), reply in zip(asked, replies):
        if reply.status == 404 and not isinstance(reply.body.get("detail"), dict):
            return ActualCounted(blocked=f"machine_version_old:{machine}")
        counted = ActualCounted.from_json(reply.body) if reply.status == 200 else None
        if counted is None:
            return unreachable(machine)
        given = ActualCounted.from_json(reply.body[GIVEN]) if GIVEN in reply.body else ActualCounted()
        if given is None:
            return unreachable(machine)
        if counted.blocked or given.blocked:
            return ActualCounted(blocked=counted.blocked or given.blocked)
        total.add(_by_share(counted, share))
        total.add(given)
    # The version before knows the head time of a child tab only by the stretches it is asked about at once: a row one tab
    # took over from another, asked for in several parts, would count that time twice there
    knows_rows = all(reply.body.get(KNOWS_ROWS) is True for reply in replies)
    if not knows_rows and len(shares) > 1 and len({span.tab for span in spans}) > 1:
        return ActualCounted(blocked=f"machine_version_old:{machine}")
    return total


def _by_share(counted: ActualCounted, share: float) -> ActualCounted:
    """`counted` with `share` of each value and of each part."""
    if share == 1.0:
        return counted
    values = {name: None if value is None else value * share for name, value in counted.values.items()}
    parts = None if counted.parts is None else [
        replace(part, pct=None if part.pct is None else part.pct * share,
                hours=None if part.hours is None else part.hours * share) for part in counted.parts]
    return replace(counted, values=values, parts=parts)


def _wire(span: WorkSpan) -> dict[str, object]:
    since = {} if span.since is None else {"since": span.since.isoformat()}
    done = {"hands": span.hands, "others_done": [moment.isoformat() for moment in span.others_done]} if span.others_done else {}
    return {"tab": span.tab, "start": span.start.isoformat(), "end": span.end.isoformat(),
            "children_end": span.children_end.isoformat(), **since, **done}


class Asked(NamedTuple):
    """What a body of `ask` asks to be counted: the stretches, the tier that holds the row, every stretch of the row on this
    machine (None where the body says nothing of the row), and whether the child tabs opened for the row are counted."""

    spans: list[WorkSpan]
    holder: str | None
    of_row: list[WorkSpan] | None
    given: bool


def request_of(body: dict) -> Asked:
    """What a body of `ask` asks, or a 400 `deck_peer_bad_actuals` for one that is not it."""
    rows, holder, row, row_spans = body.get("spans"), body.get("holder"), body.get("row", ""), body.get("row_spans")
    if (isinstance(rows, list) and (holder is None or isinstance(holder, str)) and isinstance(row, str)
            and (row_spans is None or isinstance(row_spans, list))):
        spans = [_span_of(entry, row) for entry in rows]
        of_row = None if row_spans is None else [_span_of(entry, row) for entry in row_spans]
        if all(span is not None for span in [*spans, *(of_row or [])]):
            return Asked(spans, holder, of_row, body.get("count_given") is True)
    raise_error(400, "deck_peer_bad_actuals", "相手の機械から届いた区間の形が正しくありません")


def _span_of(row: object, written: str) -> WorkSpan | None:
    if not isinstance(row, dict) or not all(isinstance(row.get(name), str) and row[name] for name in ("tab", "start", "end")):
        return None
    start, end = parse_time(row["start"]), parse_time(row["end"])
    if start is None or end is None:
        return None
    since = parse_time(row["since"]) if isinstance(row.get("since"), str) else None
    hands, listed = row.get("hands", 1), row.get("others_done", [])
    if not (isinstance(hands, int) and isinstance(listed, list) and hands > len(listed)):
        return None
    done = tuple(parse_time(moment) if isinstance(moment, str) else None for moment in listed)
    if any(moment is None for moment in done):
        return None
    if "children_end" not in row:  # a version before this one sends none: it counts the children up to the end of the stretch
        return WorkSpan(row["tab"], start, end, end, since=since, row=written)
    until = parse_time(row["children_end"]) if isinstance(row["children_end"], str) else None
    # the values go back whole and the side that asks takes the share: what is left of `hands` is all this side weighs
    return None if until is None else WorkSpan(row["tab"], start, end, until, since=since, row=written, hands=hands, others_done=done)
