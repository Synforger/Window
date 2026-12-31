"""The one place a request for a tab of another machine is told apart, before it reaches a router: passed on, answered
here or refused, by the table of `door_table.py`. A request that names no such tab goes through untouched after one
look. The doors of a new tab name the machine instead (`?peer=`) and are told apart here too. Installed by
`backend/main.py` inside the other middleware, so that the origin table, the operator's doors and the
compression see these requests as they see any other.
"""
from __future__ import annotations

import asyncio
import json
import logging
import posixpath
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode

from starlette.exceptions import HTTPException
from starlette.routing import compile_path, get_route_path
from starlette.types import ASGIApp, Receive, Scope, Send

from backend._common import list_pins
from backend._common.local_door import from_this_machine_scope
from backend._common.state import is_read_aloud
from backend._common.tab_id import is_tab_id
from backend._generated.http_endpoints import CALLER_BY_DOOR as HTTP_DOORS
from backend._generated.ws_channels import CALLER_BY_DOOR as WS_DOORS
from backend.documents import convert
from backend.peer_tabs import agent_choices, refusals
from backend.peer_tabs.door_table import (
    ANSWER_HERE,
    DOWNLOAD,
    EXTENSIONS,
    FORM_BODY,
    JSON_BODY,
    OPEN_PAGE,
    PAGE,
    PAGE_PREFIX,
    PIN_HERE,
    TAB_CLOSED,
    TAB_MADE,
    TAB_ROW,
    TAB_SETTINGS,
    Door,
    open_door,
    open_peer_door,
)
from backend.peer_tabs.peer_board import ShownPeer, board, shown_peers
from backend.peer_tabs.peer_download import PeerDownload
from backend.peer_tabs.peer_extensions import tab_extensions
from backend.peer_tabs.peer_http import PeerAnswer, PeerUnconfirmed, PeerUnreachable, ask
from backend.peer_tabs.peer_socket import relay
from backend.peer_tabs.pin_here import change_pin
from backend.peer_tabs.request_rewrite import (
    carried_answer_headers,
    carried_request_headers,
    download_headers,
    file_query,
    form_marked_aloud,
    form_without_local_fields,
    json_marked_aloud,
    json_without_local_fields,
    new_tab_body,
    page_address,
    page_headers,
    settings_of_tab,
)

logger = logging.getLogger(__name__)

#: Paths that carry a folder's name of this machine, which may well be the id of the other machine's tab.
FREE_PATHS = ("/file/view/",)
WEBSOCKET_POLICY_VIOLATION = 1008
#: Every door of the main app as the ledger writes it, to name the route of a request no router will see.
_LEDGER = tuple((method, template, compile_path(template)[0])
                for app, method, template in {**HTTP_DOORS, **WS_DOORS} if app == "main")


def _peer_tab(scope: Scope) -> tuple[ShownPeer, str] | None:
    """The other machine's tab the request names in its path or its `session_id`, and the machine; None for none."""
    path = get_route_path(scope)
    if not path.startswith(FREE_PATHS):
        for segment in path.split("/"):
            if (peer := board.owner_of(segment)) is not None:
                return peer, segment
    if query := scope.get("query_string"):
        for name, value in parse_qsl(query.decode("latin-1")):
            if name == "session_id" and (peer := board.owner_of(value)) is not None:
                return peer, value
    return None


def _peer_door(scope: Scope) -> tuple[Door, str] | None:
    """The door named by the machine that the request comes to, and the machine it names; None for any other request."""
    if scope["type"] != "http" or not (query := scope.get("query_string")):
        return None
    named = dict(parse_qsl(query.decode("latin-1"), keep_blank_values=True))
    if "peer" not in named:
        return None
    door = open_peer_door(scope["method"], get_route_path(scope))
    return None if door is None else (door, named["peer"])


def _name_route(scope: Scope) -> None:
    """Put the route's template into the scope, as the router would: the watch of the operator's doors and the count of
    origins read it from there."""
    method = "WS" if scope["type"] == "websocket" else scope.get("method")
    path = get_route_path(scope)
    for door_method, template, pattern in _LEDGER:
        if door_method == method and pattern.match(path):
            scope["route"] = SimpleNamespace(path_format=template)
            return


async def _send(send: Send, status: int, headers: list[tuple[bytes, bytes]], body: bytes) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [*headers, (b"content-length", str(len(body)).encode("ascii"))]})
    await send({"type": "http.response.body", "body": body})


async def _send_json(send: Send, status: int, value: object) -> None:
    body = json.dumps(value, ensure_ascii=False).encode("utf-8")
    await _send(send, status, [(b"content-type", b"application/json")], body)


async def _refuse(send: Send, code: str, peer: ShownPeer) -> None:
    status, detail = refusals.refusal(code, peer.name)
    await _send_json(send, status, {"detail": detail})


async def _pin(receive: Receive, send: Send, peer: ShownPeer, tab_id: str) -> None:
    body = await _read_body(receive)
    if body is None:
        return
    try:
        await _send_json(send, 200, change_pin(peer, tab_id, body))
    except HTTPException as refused:
        await _send_json(send, refused.status_code, {"detail": refused.detail})


async def _until_left(receive: Receive) -> None:
    while (await receive())["type"] != "http.disconnect":
        pass


async def _hand_on(receive: Receive, send: Send, download: PeerDownload, headers_of) -> None:
    """Hand the answer of `download` on as it comes, until its end or until the screen leaves. An answer that stops
    before its end is left unfinished, so that the screen's browser sees it failed."""
    status, headers = await download.head()

    async def pour() -> None:
        await send({"type": "http.response.start", "status": status, "headers": headers_of(headers)})
        async for chunk in download.chunks():
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
        await send({"type": "http.response.body", "body": b""})

    pouring, leaving = asyncio.create_task(pour()), asyncio.create_task(_until_left(receive))
    try:
        await asyncio.wait({pouring, leaving}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        pouring.cancel()
        leaving.cancel()
        poured, _ = await asyncio.gather(pouring, leaving, return_exceptions=True)
    if isinstance(poured, PeerUnconfirmed):
        logger.warning("peer tabs: an answer stopped before its end: %s", poured)
    elif isinstance(poured, Exception) and not isinstance(poured, OSError):  # an OSError: the screen is gone
        raise poured


async def _read_body(receive: Receive) -> bytes | None:
    """The whole body of the request, None when the sender left before the end of it."""
    chunks = []
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return None
        chunks.append(message.get("body") or b"")
        if not message.get("more_body"):
            return b"".join(chunks)


def _with_effect(door: Door, peer: ShownPeer, tab_id: str | None,
                 answer: PeerAnswer) -> tuple[list[tuple[bytes, bytes]], bytes]:
    """Do what a successful answer of `door` means for this screen's list. → the headers and body the screen gets."""
    headers = carried_answer_headers(answer.headers)
    if door.effect == TAB_CLOSED:
        board.forget(peer.name, tab_id)
    elif door.effect == TAB_SETTINGS:
        return [(b"content-type", b"application/json")], settings_of_tab(answer.body, tab_id)
    elif door.effect in (TAB_ROW, TAB_MADE):
        try:
            row = json.loads(answer.body)
        except ValueError:
            row = None
        keep = board.add_made if door.effect == TAB_MADE else board.adopt
        if isinstance(row, dict) and is_tab_id(str(row.get("id"))) and (listed := keep(peer.name, row)):
            return headers, json.dumps(listed, ensure_ascii=False).encode("utf-8")
    return headers, answer.body


class PeerGate:
    """Pure ASGI middleware: the requests for a tab of another machine stop here."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        found = _peer_tab(scope) if scope["type"] in ("http", "websocket") else None
        if found is None:
            if (named := _peer_door(scope)) is None:
                await self.app(scope, receive, send)
            else:
                await self._ask_machine(scope, receive, send, *named)
            return
        peer, tab_id = found
        _name_route(scope)
        is_program_here = from_this_machine_scope(scope)
        if scope["type"] == "websocket":
            if not is_program_here and open_door("WS", get_route_path(scope), tab_id):
                await self._join(scope, receive, send, peer)
                return
            code = refusals.SCREEN_ONLY if is_program_here else refusals.NOT_HERE
            await send({"type": "websocket.close", "code": WEBSOCKET_POLICY_VIOLATION, "reason": code})
            return
        door = open_door(scope["method"], get_route_path(scope), tab_id)
        if door is None:
            await _refuse(send, refusals.NOT_HERE, peer)
        elif is_program_here:
            await _refuse(send, refusals.SCREEN_ONLY, peer)
        elif door.handling == ANSWER_HERE:
            await self.app(scope, receive, send)
        elif door.handling == PIN_HERE:
            await _pin(receive, send, peer, tab_id)
        elif door.handling in (DOWNLOAD, PAGE):
            await self._stream(scope, receive, send, door, peer, tab_id)
        elif door.handling == OPEN_PAGE:
            await self._open_page(scope, send, peer, tab_id)
        elif door.handling == EXTENSIONS:
            await self._extensions(scope, send, peer, tab_id)
        else:
            await self._pass_on(scope, receive, send, door, peer, tab_id)

    async def _ask_machine(self, scope: Scope, receive: Receive, send: Send, door: Door, name: str) -> None:
        """A door named by the machine. A name that shows no tabs here is refused: the request must not be answered by
        this machine instead."""
        _name_route(scope)
        peer = shown_peers().get(name)
        if peer is None:
            status, detail = refusals.refusal(refusals.NOT_HERE, name)
            await _send_json(send, status, {"detail": detail})
        elif from_this_machine_scope(scope):
            await _refuse(send, refusals.SCREEN_ONLY, peer)
        else:
            await self._pass_on(scope, receive, send, door, peer, None)

    async def _stream(self, scope: Scope, receive: Receive, send: Send, door: Door, peer: ShownPeer,
                      tab_id: str) -> None:
        query = scope.get("query_string", b"").decode("latin-1")
        headers_of = download_headers
        if door.handling == PAGE:
            # Read at use: the file doors are a router, which this module is imported before.
            from backend.routes.files import VIEW_CSP  # noqa: PLC0415
            path = get_route_path(scope).removeprefix(f"{PAGE_PREFIX}{tab_id}")
            if ".." in path.split("/"):  # a proxy on the way could fold it into another door
                await _send(send, 404, [(b"content-type", b"application/json")], b'{"detail": "Not Found"}')
                return
            target = "/file/view" + quote(path) + (f"?{query}" if query else "")

            def headers_of(headers):
                return page_headers(headers, VIEW_CSP)
        else:
            target = f"{quote(get_route_path(scope))}?{file_query(query, tab_id)}"
        headers = carried_request_headers(scope.get("headers") or ())
        with PeerDownload(peer.url, target, headers=headers, timeout_sec=door.timeout_sec) as download:
            try:
                await _hand_on(receive, send, download, headers_of)
            except (PeerUnreachable, PeerUnconfirmed) as error:  # before anything was sent to the screen
                logger.warning("peer tabs: %s gave no answer to %s: %s", peer.name, door.template, error)
                if isinstance(error, PeerUnreachable):
                    board.note_unreachable(peer.name)
                await _refuse(send, refusals.UNREACHABLE, peer)

    async def _extensions(self, scope: Scope, send: Send, peer: ShownPeer, tab_id: str) -> None:
        """`/extensions` for a tab of the other machine: its extensions, with addresses this screen may open."""
        headers = dict(scope.get("headers") or ())
        screen_hosts = [headers.get(name, b"").decode("latin-1") for name in (b"host", b"x-forwarded-host")]
        try:
            listed = await tab_extensions(peer, tab_id, screen_hosts)
        except (PeerUnreachable, PeerUnconfirmed) as error:
            logger.warning("peer tabs: %s gave no extensions: %s", peer.name, error)
            if isinstance(error, PeerUnreachable):
                board.note_unreachable(peer.name)
            await _refuse(send, refusals.UNREACHABLE, peer)
            return
        await _send_json(send, 200, listed)

    async def _open_page(self, scope: Scope, send: Send, peer: ShownPeer, tab_id: str) -> None:
        """`/file/open` for a page or a document of the other machine: find the folder's full path there, and turn to
        the address of that file here."""
        values = dict(parse_qsl(scope.get("query_string", b"").decode("latin-1")))
        written = values.get("path", "")
        folder, name = posixpath.split(written)
        if Path(name).suffix.lower() not in (".html", ".htm") and convert.kind_of(Path(name)) is None:
            await _send(send, 415, [(b"content-type", b"application/json")], b'{"detail": "Unsupported media type"}')
            return
        query = urlencode({"path": folder or ".", "session_id": tab_id})
        try:
            answer = await ask(peer.url, "GET", f"/files/tree?{query}")
        except (PeerUnreachable, PeerUnconfirmed) as error:
            logger.warning("peer tabs: %s gave no folder to open a page in: %s", peer.name, error)
            await _refuse(send, refusals.UNREACHABLE, peer)
            return
        if answer.status != 200:
            await _send(send, answer.status, carried_answer_headers(answer.headers), answer.body)
            return
        try:
            location = page_address(tab_id, str(json.loads(answer.body)["path"]), name)
        except (ValueError, KeyError, TypeError):
            logger.warning("peer tabs: %s answered a folder with no path", peer.name)
            await _refuse(send, refusals.UNREACHABLE, peer)
            return
        await _send(send, 307, [(b"location", location.encode("latin-1"))], b"")

    async def _join(self, scope: Scope, receive: Receive, send: Send, peer: ShownPeer) -> None:
        query = scope.get("query_string", b"").decode("latin-1")
        target = quote(get_route_path(scope)) + (f"?{query}" if query else "")
        _, detail = refusals.refusal(refusals.UNREACHABLE, peer.name)
        if not await relay(peer.url, target, receive, send, lost_reason=refusals.UNREACHABLE,
                           lost_message=detail["message"]):
            board.note_unreachable(peer.name)

    async def _pass_on(self, scope: Scope, receive: Receive, send: Send, door: Door, peer: ShownPeer,
                       tab_id: str | None) -> None:
        body = await _read_body(receive)
        if body is None:
            return
        headers = carried_request_headers(scope.get("headers") or (), door.carried)
        content_type = dict(headers).get("content-type", "")
        if door.effect == TAB_MADE:
            body = new_tab_body(body, peer.agent)
        elif door.body == JSON_BODY:
            body = json_without_local_fields(body)
        elif door.body == FORM_BODY:
            body = form_without_local_fields(content_type, body)
        if body is None:  # what cannot be read cannot be cleaned
            await _refuse(send, refusals.NOT_HERE, peer)
            return
        if door.is_message and is_read_aloud(tab_id):  # a speaker of this screen: the other machine does not know it
            body = json_marked_aloud(body) if door.body == JSON_BODY else form_marked_aloud(content_type, body)
        query = scope.get("query_string", b"").decode("latin-1")
        if door.is_named_by_peer:
            query = ""
        elif door.is_named_by_query:
            query = file_query(query, tab_id)
        target = quote(get_route_path(scope)) + (f"?{query}" if query else "")
        is_read = door.method == "GET"
        try:
            answer = await ask(peer.url, door.method, target, headers=headers, body=None if is_read else body,
                               timeout_sec=door.timeout_sec)
        except PeerUnreachable as error:
            logger.warning("peer tabs: %s could not be reached: %s", peer.name, error)
            board.note_unreachable(peer.name)
            await _refuse(send, refusals.UNREACHABLE, peer)
        except PeerUnconfirmed as error:
            logger.warning("peer tabs: %s gave no answer to %s %s: %s", peer.name, door.method, door.template, error)
            if door.changes_list:  # it may have been done
                board.read_again(peer.name)
            # a read that got no answer delivered nothing
            await _refuse(send, refusals.UNREACHABLE if is_read else refusals.UNCONFIRMED, peer)
        else:
            if answer.status // 100 == 2:
                answered_headers, answered = _with_effect(door, peer, tab_id, answer)
            else:
                answered_headers, answered = carried_answer_headers(answer.headers), answer.body
            if door.changes_list:
                board.read_again(peer.name)
            await _send(send, answer.status, answered_headers, answered)


def install(app: Any) -> None:
    """Register the gate on the main app (called from `backend/main.py` before the other middleware is added) with the
    door of the choices of a new tab, and have the pins of the other machines' tabs kept."""
    app.add_middleware(PeerGate)
    app.include_router(agent_choices.router)
    list_pins.keep_also(board.pinned_tabs)
