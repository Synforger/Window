"""The four errors of a peer tab, as the screen reads them (`{code, message, params}`). Pure. Used by `peer_gate.py`
and by the stream's control (`routes/unified_stream.py`).
"""
from __future__ import annotations

#: The door is not open for a tab of another machine.
NOT_HERE = "peer_tab_not_here"
#: A program on this machine asked for it directly: only the operator's screen may.
SCREEN_ONLY = "peer_tab_screen_only"
#: The other machine cannot be connected to: nothing arrived.
UNREACHABLE = "peer_tab_unreachable"
#: It was sent and no answer came: it may have arrived.
UNCONFIRMED = "peer_tab_unconfirmed"

_STATUSES = {NOT_HERE: 409, SCREEN_ONLY: 403, UNREACHABLE: 503, UNCONFIRMED: 504}
_MESSAGES = {
    NOT_HERE: "この操作は、 {peer} の画面でしてください",
    SCREEN_ONLY: "この画面のつなぎ先では、 別の機械のタブは使えません",
    UNREACHABLE: "{peer} につながりません。 届いていません",
    UNCONFIRMED: "{peer} の答えがありません。 届いたか確かめてください",
}


def refusal(code: str, peer: str) -> tuple[int, dict]:
    """The status and the `detail` of the error `code` about a tab of the machine `peer`."""
    return _STATUSES[code], {"code": code, "message": _MESSAGES[code].format(peer=peer), "params": {"peer": peer}}
