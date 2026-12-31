"""A screen's list and stream with tabs of another machine: the rows and marks, the conversation across a cut, what a
program on this machine gets, and nothing left behind."""
import asyncio
import json
import time

from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

import backend.routes.unified_stream as unified
from backend.main import app
from backend.peer_tabs import board
from backend.tests.async_run import run
from backend.tests.peer_tabs.conftest import (
    CHILD_TAB,
    NORMAL_TAB,
    SCREEN,
    TIER_TAB,
    learn,
    peer_threads,
    until,
)

LOCAL_TAB = "ses_dddddddddddd"
PROGRAM = ("127.0.0.1", 50000)


def _request(client: tuple[str, int], query: str = "") -> Request:
    return Request({"type": "http", "method": "GET", "path": "/stream/unified", "client": client, "headers": [],
                    "query_string": query.encode()})


def _local_tab(state) -> None:
    state.sessions_meta.clear()
    state.sessions_meta[LOCAL_TAB] = state.SessionDef(id=LOCAL_TAB, agent_id="agent_a", title="here", created_at=0)
    state.stream_states[LOCAL_TAB] = state.StreamState(agent_id="agent_a")
    state.agent_status[LOCAL_TAB] = state._make_agent_status("agent_a")


class Screen:
    """One stream as a client holds it, read frame by frame."""

    def __init__(self, client: tuple[str, int] = SCREEN, conn: str = "screen-1", query: str = "") -> None:
        self.client, self.conn, self.query = client, conn, query
        self.frames: list[dict] = []

    async def __aenter__(self) -> "Screen":
        response = await unified.stream_unified(_request(self.client, f"conn={self.conn}&{self.query}"))
        self._body = response.body_iterator
        self._reader = asyncio.create_task(self._read())
        await until(lambda: self.of("deck"))
        return self

    async def __aexit__(self, *error: object) -> None:
        self._reader.cancel()
        await asyncio.gather(self._reader, return_exceptions=True)
        await self._body.aclose()

    async def _read(self) -> None:
        async for text in self._body:
            self.frames.append(json.loads(text.removeprefix("data: ")))

    async def control(self, body: dict, client: tuple[str, int] | None = None) -> object:
        return await unified.stream_unified_control(self.conn, body, _request(client or self.client))

    def of(self, channel: str) -> list[dict]:
        return [frame for frame in self.frames if frame["ch"] == channel]

    def latest(self, channel: str) -> dict:
        return self.of(channel)[-1]["data"]

    def rows(self) -> list[str]:
        return [frame["ev"]["uuid"] for frame in self.of("jsonl") if "uuid" in frame["ev"]]


def _marks(home) -> None:
    """Make the other machine's streams say that the tier tab works."""
    def on_stream(stream) -> None:
        if "jsonl" not in stream.query:
            stream.push({"ch": "status", "data": {TIER_TAB: {"ctx_pct": 7}, CHILD_TAB: {"ctx_pct": 8}}})
            stream.push({"ch": "overview", "data": {
                TIER_TAB: {"busy": True, "title": "A", "tier": "tiers/A", "pin": 1, "pin_folder": "x"},
                CHILD_TAB: {"busy": True, "title": "child", "tier": "tiers/A"}}})
            stream.push({"ch": "deck", "data": {"revisions": {"home-only": 1}, "your_turn": 9}})
    home.on_stream = on_stream


def test_the_list_adds_the_chosen_tabs_for_a_screen_that_asks(peers):
    _local_tab(peers.state)
    learn()
    screen, program = TestClient(app, client=SCREEN), TestClient(app)
    plain = screen.get("/sessions").json()
    assert [row["id"] for row in plain] == [LOCAL_TAB]
    rows = screen.get("/sessions", params={"peers": 1}).json()
    assert [(row["id"], row.get("peer"), row["agent_id"]) for row in rows] == [
        (LOCAL_TAB, None, "agent_a"), (NORMAL_TAB, "home", "agent_a"), (TIER_TAB, "home", "agent_a"),
        (CHILD_TAB, "home", "agent_a")]
    assert (rows[1]["pin"], rows[1]["pin_folder"], rows[1]["list_in_other"]) == (None, None, True)
    assert (rows[3]["parent_id"], rows[3]["child"]) == (TIER_TAB, True)
    assert program.get("/sessions", params={"peers": 1}).json() == plain


def test_a_screens_stream_carries_the_marks_of_the_chosen_tabs(peers):
    _local_tab(peers.state)
    _marks(peers.home)

    async def look() -> None:
        async with Screen() as screen:
            await until(lambda: screen.of("overview") and screen.latest("overview").get(TIER_TAB, {}).get("busy"))
            await until(lambda: TIER_TAB in screen.latest("status"))
            overview = screen.latest("overview")
            assert set(overview) == {LOCAL_TAB, TIER_TAB, NORMAL_TAB, CHILD_TAB}
            assert (overview[TIER_TAB]["peer"], overview[TIER_TAB]["unreachable"], overview[TIER_TAB]["pin"]) == (
                "home", False, None)
            assert overview[NORMAL_TAB]["busy"] is False and "peer" not in overview[LOCAL_TAB]
            assert set(screen.latest("status")) == {LOCAL_TAB, TIER_TAB, CHILD_TAB}
            assert "home-only" not in json.dumps(screen.of("deck"))
            assert len(peers.home.status_streams()) == 1 and not peers.home.jsonl_streams()

    run(look())


def test_a_program_here_and_another_backend_get_this_machines_tabs_only(peers):
    _local_tab(peers.state)
    learn()
    reads, streams = peers.home.list_reads, len(peers.home.streams)

    async def look() -> None:
        for client, conn in ((PROGRAM, "program"), (SCREEN, "peer-tabs-other-machine")):
            async with Screen(client, conn, f"jsonl={TIER_TAB},{LOCAL_TAB}") as screen:
                await asyncio.sleep(0.1)
                assert set(screen.latest("overview")) == {LOCAL_TAB} == set(screen.latest("status"))
                assert {frame["ev"]["sid"] for frame in screen.of("jsonl")} == {LOCAL_TAB}

    run(look())
    assert (peers.home.list_reads, len(peers.home.streams)) == (reads, streams)


#: The record of the tier tab on the other machine: `(position, uuid)`; the second row is two events.
RECORD = [(100, "a"), (200, "b1"), (200, "b2"), (300, "c")]


def _event(uuid: str, tab: str = TIER_TAB) -> dict:
    return {"type": "user_message", "sid": tab, "uuid": uuid}


def _replay(stream, record) -> None:
    start = stream.offsets.get(TIER_TAB) or 0
    for position, uuid in record:
        if position > start:
            stream.push({"ch": "jsonl", "pos": position, "ev": _event(uuid)})


def test_a_cut_conversation_goes_on_with_no_row_missing_or_twice(peers):
    def on_stream(stream) -> None:
        if "jsonl" not in stream.query:
            return
        if len(peers.home.jsonl_streams()) == 1:
            _replay(stream, RECORD[:2])  # cut in the middle of the second row
            stream.cut()
        else:
            _replay(stream, RECORD)
            stream.push({"ch": "jsonl", "pos": 400, "ev": _event("other", CHILD_TAB)})
            stream.push({"ch": "subagents", "sid": CHILD_TAB, "data": {}})

    peers.home.on_stream = on_stream

    async def look() -> None:
        async with Screen(query=f"jsonl={TIER_TAB}") as screen:
            await until(lambda: "c" in screen.rows())
            await asyncio.sleep(0.1)
            assert screen.rows() == ["a", "b1", "b2", "c"]
            assert not screen.of("subagents")
            assert peers.home.jsonl_streams()[1].offsets == {TIER_TAB: 199}

    run(look())


def test_the_controls_of_a_screen_go_to_the_tabs_machine(peers):
    _local_tab(peers.state)
    learn()

    async def look() -> None:
        async with Screen() as screen:
            answer = await screen.control({"op": "jsonl", "sids": [{"sid": TIER_TAB, "from": 50}]})
            assert answer["subscribed"] == [TIER_TAB]
            await until(lambda: peers.home.jsonl_streams())
            (link,) = peers.home.jsonl_streams()
            assert link.offsets == {TIER_TAB: 50}
            # before the machine's greeting is in, changes are gathered and told in an order of their own
            await until(lambda: unified._conns[screen.conn].peers._links["home"].is_ready)
            await screen.control({"op": "jsonl", "sids": [{"sid": TIER_TAB, "from": 50},
                                                          {"sid": NORMAL_TAB, "from": None}]})
            await screen.control({"op": "view", "sid": TIER_TAB})
            await screen.control({"op": "subagents", "sid": TIER_TAB})
            await until(lambda: len(peers.home.controls()) >= 3)
            assert [(conn, body["op"]) for conn, body in peers.home.controls()] == [
                (link.conn, "jsonl"), (link.conn, "view"), (link.conn, "subagents")]
            link.push({"ch": "subagents", "sid": TIER_TAB, "data": {"subagents": []}})
            await until(lambda: screen.of("subagents"))
            stopped = await screen.control({"op": "stop", "sid": TIER_TAB})
            assert json.loads(stopped.body) == {"ok": True}
            assert peers.home.controls()[-1] == (link.conn, {"op": "stop", "sid": TIER_TAB})
            await screen.control({"op": "subagents", "sid": None})
            await screen.control({"op": "jsonl", "sids": []})
            await until(lambda: link not in peers.home.open_streams)

    run(look())


def test_a_program_here_controls_no_tab_of_another_machine(peers):
    _local_tab(peers.state)
    learn()

    async def look() -> None:
        async with Screen() as screen:
            answer = await screen.control({"op": "jsonl", "sids": [{"sid": TIER_TAB}, {"sid": LOCAL_TAB}]}, PROGRAM)
            assert answer["subscribed"] == [LOCAL_TAB]
            for operation in ("view", "stop", "subagents"):
                try:
                    await screen.control({"op": operation, "sid": TIER_TAB}, PROGRAM)
                except HTTPException as refused:
                    assert (refused.status_code, refused.detail["code"]) == (403, "peer_tab_screen_only"), operation
                else:
                    raise AssertionError(f"{operation} went through")
            await asyncio.sleep(0.1)
            assert not peers.home.jsonl_streams() and not peers.home.controls()

    run(look())


def test_a_machine_that_never_answers_holds_nothing_up(peers):
    _local_tab(peers.state)
    peers.home.delay_sec = 2.0

    async def look() -> None:
        started = time.monotonic()
        async with Screen(query=f"jsonl={TIER_TAB},{LOCAL_TAB}") as screen:
            assert time.monotonic() - started < 1.0
            assert set(screen.latest("overview")) == {LOCAL_TAB}
        assert time.monotonic() - started < 1.5

    run(look())


def test_a_machine_that_stops_answering_leaves_its_rows_marked_and_this_one_goes_on(peers):
    _local_tab(peers.state)
    _marks(peers.home)

    async def look() -> None:
        async with Screen() as screen:
            await until(lambda: screen.latest("overview").get(TIER_TAB, {}).get("busy"))
            peers.home.close()
            await until(lambda: screen.latest("overview")[TIER_TAB]["unreachable"])
            row = screen.latest("overview")[TIER_TAB]
            assert (row["busy"], row["waiting_input"]) == (False, False)
            peers.state.sessions_meta[LOCAL_TAB].title = "renamed"
            peers.state.sessions_overview.notify()
            await until(lambda: screen.latest("overview")[LOCAL_TAB]["title"] == "renamed")

    run(look())


def test_nothing_of_a_screen_is_left_after_it_closes(peers):
    # threads an earlier test left waiting on its own slow machine are not this one's
    before = set(peer_threads())

    async def look() -> None:
        async with Screen(query=f"jsonl={TIER_TAB}") as screen:
            await until(lambda: peers.home.jsonl_streams() and screen.of("overview"))
        await until(lambda: not peers.home.open_streams)
        await until(lambda: not set(peer_threads()) - before)

    run(look())
    assert board.status_conn_id("home") is None


def test_one_heartbeat_takes_the_unreachable_mark_off(peers):
    _marks(peers.home)

    async def look() -> None:
        async with Screen() as screen:
            await until(lambda: screen.latest("overview").get(TIER_TAB, {}).get("busy"))
            board.note_unreachable("home")
            await until(lambda: screen.latest("overview")[TIER_TAB]["unreachable"])
            peers.home.status_streams()[0].push({"ch": "sys", "_hb": 1})
            await until(lambda: not screen.latest("overview")[TIER_TAB]["unreachable"])

    run(look())


def test_a_list_still_being_read_is_dropped_with_the_screen(peers):
    peers.home.delay_sec = 5.0
    before = set(peer_threads())

    async def look() -> None:
        async with Screen():
            await asyncio.sleep(0.1)
        await until(lambda: not set(peer_threads()) - before, timeout_sec=1.0)

    run(look())


def test_the_list_is_read_again_when_the_machines_tabs_change(peers):
    _marks(peers.home)

    async def look() -> None:
        async with Screen() as screen:
            await until(lambda: screen.latest("overview").get(TIER_TAB, {}).get("busy"))
            reads = peers.home.list_reads
            peers.home.status_streams()[0].push({"ch": "overview", "data": {TIER_TAB: {"tier": "tiers/A"}}})
            await until(lambda: peers.home.list_reads > reads)

    run(look())
