"""The extensions of a tab of another machine, as this screen is given them: that machine's list cut to the tab, each
with one address (`extension_address.py`). Asks the other machine. Called by `peer_gate.py`.

This machine's screen cannot ask whether an extension of another origin is there, so one whose address is its place
alone is asked for here with one HEAD, and left out unless it answers 2xx, as this machine's screen leaves out its own.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterable

from backend.peer_tabs.extension_address import (
    extension_address,
    is_extension_id,
    is_served_at_its_place,
    place_of,
)
from backend.peer_tabs.peer_board import ShownPeer
from backend.peer_tabs.peer_http import PeerUnconfirmed, ask

logger = logging.getLogger(__name__)


async def tab_extensions(peer: ShownPeer, tab_id: str, screen_hosts: Iterable[str]) -> list[dict]:
    """The extensions the tab `tab_id` of `peer` has: `{id, title, icon, path, view, peer, url}`, `url` None when this
    screen is not to open it. Raises `PeerUnreachable` or `PeerUnconfirmed` when the machine gave no list, so that no
    list is told apart from a list with nothing in it."""
    answer = await ask(peer.url, "GET", "/extensions")
    try:
        declared = json.loads(answer.body) if answer.status == 200 else None
    except ValueError:
        declared = None
    if not isinstance(declared, list):
        raise PeerUnconfirmed(f"no list of extensions (status {answer.status})")
    rows = [row for row in declared if isinstance(row, dict) and is_extension_id(row.get("id"))]
    there = await asyncio.gather(*(_is_there(peer, row, tab_id) for row in rows))
    return [_shown(row, tab_id, peer, screen_hosts) for row, is_there in zip(rows, there) if is_there]


async def _is_there(peer: ShownPeer, row: dict, tab_id: str) -> bool:
    if not is_served_at_its_place(row, tab_id, peer.url):
        return True
    try:
        answer = await ask(peer.url, "HEAD", place_of(row["id"]))
    except PeerUnconfirmed as error:  # its own server does not answer behind the proxy
        logger.info("peer tabs: %s gave no answer at an extension's place: %s", peer.name, error)
        return False
    return 200 <= answer.status < 300


def _shown(row: dict, tab_id: str, peer: ShownPeer, screen_hosts: Iterable[str]) -> dict:
    title, icon = row.get("title"), row.get("icon")
    return {
        "id": row["id"],
        "title": title if isinstance(title, str) else row["id"],
        "icon": icon if isinstance(icon, str) else "",
        "path": place_of(row["id"]),
        "view": "page" if row.get("view") == "page" else "band",
        "peer": peer.name,
        "url": extension_address(row, tab_id, peer.url, screen_hosts),
    }
