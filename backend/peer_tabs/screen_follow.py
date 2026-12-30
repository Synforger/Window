"""The conversations of another machine's tabs one screen reads. For each machine a screen reads a tab of, one stream of
its own is held there, subscribed to what the screen subscribed; only the `jsonl` and `subagents` frames of those tabs
come back. A cut stream is opened again from where each tab was (`resume_filter.py`). Made by the screen's stream
(`routes/unified_stream.py`) and closed with it.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from urllib.parse import urlencode

from backend.peer_tabs.peer_board import PeerBoard, ShownPeer, new_peer_conn_id
from backend.peer_tabs.peer_http import PeerAnswer, PeerUnconfirmed, PeerUnreachable, ask
from backend.peer_tabs.peer_stream import PeerStream
from backend.peer_tabs.resume_filter import ResumeFilter

_JSON = (("content-type", "application/json"),)


class ScreenFollow:
    """What one screen asked for of the tabs that are not on this machine. `deliver` puts a frame into its stream.

    An id that no machine is known to have yet is kept: it is followed once the machine's list names it.
    """

    def __init__(self, board: PeerBoard, deliver: Callable[[dict], None]) -> None:
        self._board = board
        self._deliver = deliver
        self._wanted: dict[str, ResumeFilter] = {}
        self._view: str | None = None
        self._subagents: str | None = None
        self._links: dict[str, _Link] = {}
        self._is_closed = False
        self._stop_listening = board.add_ownership_listener(self._reconcile)

    def follow(self, offsets: dict[str, int | None]) -> None:
        """The conversations the screen subscribes now, each with the offset it has; they replace the earlier ones."""
        kept = {}
        for tab, start in offsets.items():
            old = self._wanted.get(tab)
            kept[tab] = old if old is not None and old.resume_from is not None else ResumeFilter(start)
        self._wanted = kept
        self._reconcile()

    def look_at(self, tab_id: str | None) -> None:
        self._view = tab_id
        self._reconcile()

    def watch_subagents(self, tab_id: str | None) -> None:
        self._subagents = tab_id
        self._reconcile()

    def followed(self) -> list[str]:
        """The subscribed tabs that are on another machine."""
        return [tab for tab in self._wanted if self._board.owner_of(tab) is not None]

    async def stop(self, tab_id: str, peer: ShownPeer) -> PeerAnswer:
        """Tell the machine of `tab_id` that the operator stopped it."""
        link = self._links.get(peer.name)
        conn_id = link.conn_id if link and link.is_ready else self._board.status_conn_id(peer.name)
        if conn_id is None:
            raise PeerUnreachable("no stream is held on the machine")
        return await ask(peer.url, "POST", f"/stream/unified/{conn_id}/control", headers=_JSON,
                         body=json.dumps({"op": "stop", "sid": tab_id}).encode("utf-8"))

    def close(self) -> None:
        self._is_closed = True
        self._stop_listening()
        for link in self._links.values():
            link.close()
        self._links.clear()

    def _reconcile(self) -> None:
        """Hold one stream on each machine that has a tab the screen reads, subscribed to just those."""
        if self._is_closed:
            return
        needed: dict[str, tuple[ShownPeer, list[str]]] = {}
        for tab in self._wanted:
            peer = self._board.owner_of(tab)
            if peer is not None:
                needed.setdefault(peer.name, (peer, []))[1].append(tab)
        subagents_peer = self._board.owner_of(self._subagents or "")
        if subagents_peer is not None:
            needed.setdefault(subagents_peer.name, (subagents_peer, []))
        view_peer = self._board.owner_of(self._view or "")
        for name in [name for name in self._links if name not in needed]:
            self._links.pop(name).close()
        for name, (peer, tabs) in needed.items():
            link = self._links.get(name)
            if link is None:
                link = self._links[name] = _Link(peer, self._filter_of, self._deliver)
            link.want(tuple(sorted(tabs)),
                      self._subagents if subagents_peer and subagents_peer.name == name else None,
                      self._view if view_peer and view_peer.name == name else None)

    def _filter_of(self, tab_id: str) -> ResumeFilter | None:
        return self._wanted.get(tab_id)


class _Link:
    """The stream one screen holds on one machine. Changes go to it as control operations, one after another; what the
    screen wants at the time of an opening goes into its query."""

    def __init__(self, peer: ShownPeer, filter_of: Callable[[str], ResumeFilter | None],
                 deliver: Callable[[dict], None]) -> None:
        self._url = peer.url
        self._filter_of = filter_of
        self._deliver = deliver
        self.conn_id = new_peer_conn_id()
        self.is_ready = False
        self._tabs: tuple[str, ...] = ()
        self._subagents: str | None = None
        self._view: str | None = None
        #: What the other machine has been told.
        self._told: tuple[tuple[str, ...], str | None, str | None] = ((), None, None)
        self._outbox: asyncio.Queue[dict] = asyncio.Queue()
        self._stream = PeerStream(self._url, self._path, on_frame=self._heard, on_down=self._lost)
        self._sender: asyncio.Task | None = None

    def want(self, tabs: tuple[str, ...], subagents: str | None, view: str | None) -> None:
        self._tabs, self._subagents, self._view = tabs, subagents, view
        if self._sender is None:
            self._sender = asyncio.create_task(self._send_loop())
            self._stream.start()
        elif self.is_ready:
            self._tell()

    def close(self) -> None:
        self._stream.close()
        if self._sender is not None:
            self._sender.cancel()

    def _path(self) -> str:
        offsets = []
        for tab in self._tabs:
            followed = self._filter_of(tab)
            if followed is None:
                continue
            followed.restart()
            offset = followed.resume_from
            offsets.append(tab if offset is None else f"{tab}:{offset}")
        query = {"conn": self.conn_id, "jsonl": ",".join(offsets)}
        if self._view:
            query["view"] = self._view
        self._told = (self._tabs, None, self._view)
        return f"/stream/unified?{urlencode(query)}"

    def _tell(self) -> None:
        tabs, subagents, view = self._told
        if self._tabs != tabs:
            offsets = [{"sid": tab, "from": followed.resume_from} for tab in self._tabs
                       if (followed := self._filter_of(tab)) is not None]
            self._outbox.put_nowait({"op": "jsonl", "sids": offsets})
        if self._subagents != subagents:
            self._outbox.put_nowait({"op": "subagents", "sid": self._subagents})
        if self._view != view:
            self._outbox.put_nowait({"op": "view", "sid": self._view})
        self._told = (self._tabs, self._subagents, self._view)

    async def _send_loop(self) -> None:
        while True:
            operation = await self._outbox.get()
            try:
                answer = await ask(self._url, "POST", f"/stream/unified/{self.conn_id}/control", headers=_JSON,
                                   body=json.dumps(operation).encode("utf-8"), is_cut_with_caller=True)
            except (PeerUnreachable, PeerUnconfirmed):
                answer = None
            if answer is None or answer.status != 200:
                self._stream.restart()  # the next opening says all of it again

    def _heard(self, frame: dict) -> None:
        channel = frame.get("ch")
        if channel == "sys" and frame.get("type") == "hello":
            self.is_ready = True
            self._tell()
        elif channel == "jsonl" and isinstance(event := frame.get("ev"), dict):
            tab = event.get("sid")
            followed = self._filter_of(tab) if tab in self._tabs else None
            if followed is not None and followed.admit(frame.get("pos"), event.get("type")):
                self._deliver(frame)
        elif channel == "subagents" and self._subagents and frame.get("sid") == self._subagents:
            self._deliver(frame)

    def _lost(self) -> None:
        self.is_ready = False
        while not self._outbox.empty():
            self._outbox.get_nowait()
