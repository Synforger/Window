"""The terminal of a tab of another machine: what is typed and what is printed cross both ways, and the screen is told
why its socket ended. The other machine's end is a WebSocket server of its own."""
import asyncio
import json
import socket as sockets
import threading

import anyio
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.exceptions import ConnectionClosed
from websockets.sync.server import ServerConnection, serve

from backend.main import app
from backend.peer_tabs import board
from backend.peer_tabs.peer_socket import relay
from backend.tests.peer_tabs.conftest import CHILD_TAB, SCREEN, TIER_TAB, learn

NOW = b"\x1b[2J the screen now"


class FarTerminal:
    """The other machine's `/ws/pty/{sid}`: records what it gets and does what the frame it gets asks."""

    def __init__(self) -> None:
        self.paths: list[str] = []
        self.received: list[str | bytes] = []
        self.is_closed = threading.Event()
        self._server = serve(self._serve, "127.0.0.1", 0, max_size=None)
        self.url = f"http://127.0.0.1:{self._server.socket.getsockname()[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def _serve(self, connection: ServerConnection) -> None:
        self.paths.append(connection.request.path)
        try:
            connection.send(NOW)
            for frame in connection:
                self.received.append(frame)
                if frame == b"refuse":
                    connection.send(json.dumps({"type": "error", "message": "unknown session"}))
                    connection.close(4004, "unknown session")
                elif frame == b"vanish":
                    connection.socket.shutdown(sockets.SHUT_RDWR)
                elif frame == b"stop":
                    connection.close(1012, "restart")
                elif isinstance(frame, bytes):
                    connection.send(b"echo " + frame)
                else:
                    connection.send(json.dumps({"type": "pong"}))
        except (ConnectionClosed, OSError):
            pass
        finally:
            self.is_closed.set()

    def close(self) -> None:
        self._server.shutdown()


@pytest.fixture
def far():
    terminal = FarTerminal()
    yield terminal
    terminal.close()


@pytest.fixture
def screen(peers, far):
    """The tabs are read from the fake machine; its address then is the terminal server's."""
    learn()
    peers.config.settings["agent_message_peers"]["home"]["url"] = far.url
    peers.config.write()
    return TestClient(app, client=SCREEN)


@pytest.mark.parametrize("tab", [TIER_TAB, CHILD_TAB])
def test_the_terminal_crosses_both_ways(screen, far, tab):
    resize = json.dumps({"type": "resize", "rows": 40, "cols": 100})
    paste = b"x" * 300_000
    typed = "あ\r".encode()
    with screen.websocket_connect(f"/ws/pty/{tab}") as terminal:
        assert terminal.receive_bytes() == NOW
        terminal.send_text(resize)
        assert terminal.receive_json() == {"type": "pong"}
        terminal.send_bytes(typed)
        assert terminal.receive_bytes() == b"echo " + typed
        terminal.send_bytes(paste)
        assert terminal.receive_bytes() == b"echo " + paste
    assert far.paths == [f"/ws/pty/{tab}"]
    assert far.received == [resize, typed, paste]
    assert far.is_closed.wait(3.0)


@pytest.mark.parametrize("turns", range(6))
def test_a_relay_stopped_while_it_ends_still_ends_the_other_machine_s_side(far, turns):
    """The screen leaves, `turns` turns of the loop later the relay itself is stopped, wherever it has got to, and the loop closes
    at once: nothing is left to hear the other machine answer the close."""
    async def leave_and_stop() -> None:
        events: asyncio.Queue[dict] = asyncio.Queue()
        is_shown = asyncio.Event()

        async def send(message: dict) -> None:
            if message["type"] == "websocket.send":
                is_shown.set()

        async def join() -> None:
            with scope:
                await relay(far.url, "/ws/pty/x", events.get, send, lost_reason="", lost_message="")

        scope = anyio.CancelScope()
        events.put_nowait({"type": "websocket.connect"})
        joined = asyncio.create_task(join())
        await is_shown.wait()
        events.put_nowait({"type": "websocket.disconnect"})
        for _ in range(turns):
            await asyncio.sleep(0)
        scope.cancel()
        await joined

    loop = asyncio.new_event_loop()
    loop.run_until_complete(leave_and_stop())
    loop.close()
    assert far.is_closed.wait(1.0)


def test_the_machines_own_close_is_passed_on_after_its_reason(screen, far):
    with screen.websocket_connect(f"/ws/pty/{TIER_TAB}") as terminal:
        terminal.receive_bytes()
        terminal.send_bytes(b"refuse")
        assert terminal.receive_json() == {"type": "error", "message": "unknown session"}
        with pytest.raises(WebSocketDisconnect) as closed:
            terminal.receive_bytes()
    assert (closed.value.code, closed.value.reason) == (4004, "unknown session")


@pytest.mark.parametrize("end", [b"vanish", b"stop"])
def test_a_machine_that_is_lost_is_told_to_the_screen(screen, far, end):
    with screen.websocket_connect(f"/ws/pty/{TIER_TAB}") as terminal:
        terminal.receive_bytes()
        terminal.send_bytes(end)
        told = terminal.receive_json()
        assert told["type"] == "error" and "home" in told["message"]
        with pytest.raises(WebSocketDisconnect) as closed:
            terminal.receive_bytes()
    assert (closed.value.code, closed.value.reason) == (1013, "peer_tab_unreachable")


def test_a_machine_that_cannot_be_reached_is_told_to_the_screen(screen, peers):
    with sockets.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        port = taken.getsockname()[1]  # closed again: a connection to it is refused
    peers.config.settings["agent_message_peers"]["home"]["url"] = f"http://127.0.0.1:{port}"
    peers.config.write()
    with screen.websocket_connect(f"/ws/pty/{TIER_TAB}") as terminal:
        assert terminal.receive_json()["type"] == "error"
        with pytest.raises(WebSocketDisconnect) as closed:
            terminal.receive_bytes()
    assert closed.value.reason == "peer_tab_unreachable"
    assert board.overview_rows()[TIER_TAB]["unreachable"]


def test_a_program_here_opens_no_terminal_of_another_machine(screen, far):
    with pytest.raises(WebSocketDisconnect) as closed:
        with TestClient(app).websocket_connect(f"/ws/pty/{TIER_TAB}"):
            pass
    assert closed.value.reason == "peer_tab_screen_only"
    assert far.paths == []
