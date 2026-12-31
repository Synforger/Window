"""The tabs of other machines this screen lists, and their marks. While one screen or more is connected, each peer with
`show_tabs` has its tab list read (at the start, every `LIST_EVERY_SEC` and when the tabs it streams change) and one
stream without a conversation held open for their status and overview. With no screen, nothing is asked of any machine;
what was read last stays, and the rows are kept in a file (`row_store.py`) so that a restart still has them, with the
tabs pinned on this screen and the tabs made from it. Used by the list, the stream, the voice doors, `peer_gate.py` and
`pin_here.py`.

Changed on the event loop only; each value a worker thread reads is replaced whole.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial

from backend import api_tabs
from backend._common import config as _config
from backend._common import list_pins
from backend._common.state import sessions_meta, sessions_overview
from backend._common.within import within
from backend.peer_tabs import row_store
from backend.peer_tabs.peer_http import PeerUnconfirmed, PeerUnreachable, ask
from backend.peer_tabs.peer_stream import PeerStream
from backend.peer_tabs.tab_choice import choose_rows, listed_row, overview_row

logger = logging.getLogger(__name__)

#: How often the other machine's tab list is read again while a screen is connected.
LIST_EVERY_SEC = 60.0
#: The beginning of the id of a stream one machine holds on another: such a stream is no screen.
PEER_CONN_PREFIX = "peer-tabs-"


@dataclass(frozen=True)
class ShownPeer:
    """A machine some of whose tabs are listed here (`agent_message_peers.<name>.show_tabs`)."""

    name: str
    url: str
    agent: str
    as_agent: str
    tiers: tuple[str, ...]


def shown_peers() -> dict[str, ShownPeer]:
    """The peers of the configuration that list tabs here, by name."""
    return {name: ShownPeer(name, peer["url"], shown["agent"], shown["as_agent"], tuple(shown["tiers"]))
            for name, peer in _config.AGENT_MESSAGE_PEERS.items() if (shown := peer.get("show_tabs"))}


def new_peer_conn_id() -> str:
    return f"{PEER_CONN_PREFIX}{uuid.uuid4().hex}"


class PeerBoard:
    """What is known of the listed tabs of every peer."""

    def __init__(self) -> None:
        self._screens = 0
        self._watches = {name: _Watch(rows=kept.rows, pinned=kept.pinned, made=kept.made)
                         for name, kept in row_store.load().items()}
        self._owners: dict[str, str] = {}
        self._listeners: set[Callable[[], None]] = set()
        self._reown()

    def screen_opened(self) -> None:
        """A screen connected: ask the peers, unless that is already going on."""
        self._screens += 1
        for name, peer in shown_peers().items():
            watch = self._watches.setdefault(name, _Watch())
            if watch.task is None:
                self._start(peer, watch)

    def screen_closed(self) -> None:
        """A screen left: with none left, ask nothing more."""
        self._screens = max(self._screens - 1, 0)
        if self._screens == 0:
            self.close()

    def close(self) -> None:
        for watch in self._watches.values():
            watch.stop()

    def owner_of(self, tab_id: str) -> ShownPeer | None:
        """The machine the listed tab `tab_id` is on; None for a tab of this machine (which wins over the other's) and
        for any other text."""
        name = self._owners.get(tab_id)
        if name is None or tab_id in sessions_meta or api_tabs.is_api_tab(tab_id):
            return None
        peer = shown_peers().get(name)
        if peer is None or all(row["id"] != tab_id for row in self._rows_of(peer)):
            return None
        return peer

    def list_rows(self) -> list[dict]:
        """The rows `GET /sessions?peers=1` adds; none for a machine whose list was never read."""
        rows = []
        for name, peer in shown_peers().items():
            for row in self._rows_of(peer):
                owner = self.owner_of(row["id"])
                if owner is not None and owner.name == name:
                    rows.append(listed_row(row, name, peer.as_agent, list_pins.fields_of(row["id"])))
        return rows

    def overview_rows(self) -> dict[str, dict]:
        out = {}
        for row in self.list_rows():
            watch = self._watches[row["peer"]]
            out[row["id"]] = overview_row(row, watch.overview.get(row["id"]), is_unreachable=not watch.is_reachable)
        return out

    def status_rows(self) -> dict[str, dict]:
        out = {}
        for row in self.list_rows():
            status = self._watches[row["peer"]].status.get(row["id"])
            if status is not None:
                out[row["id"]] = status
        return out

    def status_conn_id(self, name: str) -> str | None:
        """The id of the stream held on the peer `name`, None when there is none."""
        watch = self._watches.get(name)
        return watch.conn_id if watch and watch.task is not None else None

    def note_unreachable(self, name: str) -> None:
        """A request to the peer `name` found no connection."""
        watch = self._watches.get(name)
        if watch is not None:
            self._lost(watch)

    def adopt(self, name: str, row: dict) -> dict | None:
        """Keep the row the peer `name` answered with (a new fork, or a tab that changed), so that the tab is known here
        before the screen reads the answer. → the row as this screen lists it, None when the peer is no longer shown."""
        watch, peer = self._watches.get(name), shown_peers().get(name)
        if watch is None or peer is None:
            return None
        old = {kept["id"]: kept for kept in watch.rows or []}
        row = {**old.get(row["id"], {}), **row}
        self._replace(watch, list({**old, row["id"]: row}.values()))
        return listed_row(row, name, peer.as_agent, list_pins.fields_of(row["id"]))

    def add_made(self, name: str, row: dict) -> dict | None:
        """A tab was made on the peer `name` from this screen: keep it listed until it is closed. → its row as this
        screen lists it, None when the peer is no longer shown."""
        watch = self._watches.setdefault(name, _Watch())
        watch.made |= {row["id"]}
        return self.adopt(name, row)

    def forget(self, name: str, tab_id: str) -> None:
        """The tab `tab_id` of the peer `name` is closed."""
        watch = self._watches.get(name)
        if watch is not None:
            watch.pinned -= {tab_id}
            watch.made -= {tab_id}
            self._replace(watch, [row for row in watch.rows or [] if row["id"] != tab_id])

    def row_of(self, peer: ShownPeer, tab_id: str) -> dict:
        """The kept row of the listed tab `tab_id` of `peer`, an empty one when it is not listed."""
        return next((row for row in self._rows_of(peer) if row["id"] == tab_id), {})

    def note_pin(self, name: str, tab_id: str, is_pinned: bool) -> None:
        """The tab `tab_id` of the peer `name` is pinned on this screen's list, or no longer is."""
        watch = self._watches.get(name)
        if watch is None:
            return
        pinned = watch.pinned | {tab_id} if is_pinned else watch.pinned - {tab_id}
        if pinned != watch.pinned:
            watch.pinned = pinned
            self._keep()

    def pinned_tabs(self) -> set[str]:
        """The tabs of other machines that are pinned here and may still be open: a machine whose list was not read, or
        that does not answer, keeps all of its own."""
        return set().union(*(watch.pinned for watch in list(self._watches.values())))

    def read_again(self, name: str) -> None:
        """Read the tab list of the peer `name` now, when it is being read at all."""
        watch = self._watches.get(name)
        if watch is not None:
            watch.stale.set()

    def add_ownership_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call `listener` whenever which tabs are on which machine changes. → what takes it off again."""
        self._listeners.add(listener)
        return partial(self._listeners.discard, listener)

    def _rows_of(self, peer: ShownPeer) -> list[dict]:
        """The kept rows of `peer` that the configuration still asks for: they are chosen again from what was kept, so a
        tier or an agent taken out of `show_tabs` lists nothing, before the list is read again too."""
        watch = self._watches.get(peer.name)
        return choose_rows(watch.rows or [], peer.agent, peer.tiers, watch.made) if watch else []

    def _start(self, peer: ShownPeer, watch: _Watch) -> None:
        watch.stale = asyncio.Event()
        watch.conn_id = new_peer_conn_id()
        path = f"/stream/unified?conn={watch.conn_id}"
        watch.stream = PeerStream(peer.url, lambda: path, on_frame=partial(self._heard, watch),
                                  on_down=partial(self._lost, watch))
        watch.stream.start()
        watch.task = asyncio.create_task(self._list_loop(peer.name, watch))

    async def _list_loop(self, name: str, watch: _Watch) -> None:
        while True:
            watch.stale.clear()
            try:
                await self._read_list(name, watch)
            except Exception:
                logger.exception("peer tabs: reading the list of %s failed", name)
            with contextlib.suppress(TimeoutError):
                await within(watch.stale.wait(), LIST_EVERY_SEC)

    async def _read_list(self, name: str, watch: _Watch) -> None:
        peer = shown_peers().get(name)
        if peer is None:
            return
        edits = watch.edits
        try:
            answer = await ask(peer.url, "GET", "/sessions", is_cut_with_caller=True)
            rows = json.loads(answer.body) if answer.status == 200 else None
        except (PeerUnreachable, PeerUnconfirmed, ValueError) as error:
            logger.debug("peer tabs: %s gave no list: %s", name, error)
            rows = None
        if not isinstance(rows, list):
            self._lost(watch)
            return
        if watch.edits != edits:  # a door changed the rows while this list was on its way: it may be older
            watch.stale.set()
            return
        # A tab pinned or made here that this list, which was read, does not hold is closed there
        there = {row.get("id") for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)}
        pinned, made = watch.pinned & there, watch.made & there
        chosen = choose_rows(rows, peer.agent, peer.tiers, made)
        is_changed = (chosen, pinned, made) != (watch.rows, watch.pinned, watch.made)
        watch.rows, watch.pinned, watch.made = chosen, pinned, made
        watch.is_reachable = True
        if is_changed:
            self._keep()
        self._reown()
        self._publish(watch)

    def _heard(self, watch: _Watch, frame: dict) -> None:
        """Take one frame of the stream held on a machine. Any frame, a heartbeat too, shows that it answers."""
        channel, data = frame.get("ch"), frame.get("data")
        if channel == "sys" and frame.get("type") == "hello":
            if not watch.is_reachable:
                watch.stale.set()  # it answers again: what changed meanwhile is in the list
        elif channel == "status" and isinstance(data, dict):
            watch.status = data
        elif channel == "overview" and isinstance(data, dict):
            watch.overview = {tab: row for tab, row in data.items() if isinstance(row, dict)}
            shape = frozenset((tab, str(row.get("tier"))) for tab, row in watch.overview.items())
            if watch.shape is not None and shape != watch.shape:
                watch.stale.set()
            watch.shape = shape
        watch.is_reachable = True
        self._publish(watch)

    def _lost(self, watch: _Watch) -> None:
        watch.is_reachable = False
        self._publish(watch)

    def _replace(self, watch: _Watch, rows: list[dict]) -> None:
        """Take `rows` as what was read last of one peer, ahead of its next list."""
        watch.rows = rows
        watch.edits += 1
        self._keep()
        self._reown()
        self._publish(watch)

    def _keep(self) -> None:
        shown = shown_peers()
        machines = {name: row_store.KeptMachine(watch.rows if name in shown else None, watch.pinned, watch.made)
                    for name, watch in self._watches.items()}
        row_store.save({name: kept for name, kept in machines.items()
                        if kept.rows is not None or kept.pinned or kept.made})

    def _reown(self) -> None:
        owners: dict[str, str] = {}
        for name, watch in self._watches.items():
            for row in watch.rows or []:
                owners.setdefault(row["id"], name)
        if owners == self._owners:
            return
        self._owners = owners
        for listener in list(self._listeners):
            listener()

    def _publish(self, watch: _Watch) -> None:
        """Wake the screens' streams when what they show of this peer changed."""
        listed = [row["id"] for row in watch.rows or []]
        picture = json.dumps([watch.rows, watch.is_reachable, [watch.status.get(tab) for tab in listed],
                              [watch.overview.get(tab) for tab in listed]], sort_keys=True)
        if picture != watch.picture:
            watch.picture = picture
            sessions_overview.notify()


@dataclass
class _Watch:
    """One peer: what was read last and, while screens are connected, what reads it."""

    #: The chosen rows of its tab list; None until the list has been read once.
    rows: list[dict] | None = None
    #: How many times a door has changed the rows.
    edits: int = 0
    #: The tabs pinned on this screen's list, replaced whole (a worker thread reads it).
    pinned: frozenset[str] = frozenset()
    #: The tabs made from this screen.
    made: frozenset[str] = frozenset()
    status: dict = field(default_factory=dict)
    overview: dict = field(default_factory=dict)
    is_reachable: bool = True
    #: The ids and tiers its overview last named.
    shape: frozenset | None = None
    picture: str = ""
    conn_id: str = ""
    task: asyncio.Task | None = None
    stream: PeerStream | None = None
    stale: asyncio.Event = field(default_factory=asyncio.Event)

    def stop(self) -> None:
        """End the reading and drop the marks, which are old by the next screen."""
        if self.task is not None:
            self.task.cancel()
        if self.stream is not None:
            self.stream.close()
        self.task, self.stream, self.shape = None, None, None
        self.status, self.overview = {}, {}


#: The process's one board.
board = PeerBoard()
