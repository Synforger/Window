"""The pin of a tab of another machine is a place in this machine's list: it is kept here with the pins of this
machine's tabs (`_common/list_pins.py`), in one table so that both are ordered together, and nothing is sent. Called by
`peer_gate.py`.
"""
from __future__ import annotations

import json

from backend._common import list_pins
from backend._common.errors import raise_error
from backend._common.list_pin_moves import ACTIONS, PIN, NotPinned
from backend.peer_tabs.peer_board import ShownPeer, board


def change_pin(peer: ShownPeer, tab_id: str, body: bytes) -> dict:
    """Do what `POST /sessions/{sid}/pin` with `body` asks for the tab `tab_id` of `peer`, as the door does for a tab of
    this machine. → its answer. Raises `HTTPException` for a refusal; nothing changes then."""
    # Read at use: the sessions door is a router, which this module is imported before.
    from backend.routes.sessions import PIN_FOLDER_LENGTH_MAX  # noqa: PLC0415
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    payload = payload if isinstance(payload, dict) else {}
    action, folder = payload.get("action"), payload.get("folder")
    if action not in ACTIONS:
        raise_error(400, "invalid_pin_action", "action は pin / up / down / unpin")
    if not isinstance(folder, str) or len(folder) > PIN_FOLDER_LENGTH_MAX:
        raise_error(400, "invalid_pin_folder", "folder は一覧の folder の key (文字列)")
    if action == PIN and board.row_of(peer, tab_id).get("parent_id"):
        raise_error(400, "pin_needs_top_tab", "留められるのは親のタブだけです")
    board.note_pin(peer.name, tab_id, True)  # before the change: it sweeps the pins of the tabs it does not know
    try:
        list_pins.change(action, folder, tab_id)
    except NotPinned:
        raise_error(409, "not_pinned", "このタブはその folder に留められていません")
    finally:
        board.note_pin(peer.name, tab_id, list_pins.fields_of(tab_id)["pin"] is not None)
    return {"ok": True, **list_pins.fields_of(tab_id)}
