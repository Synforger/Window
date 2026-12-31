"""One request to another machine's backend, on a thread of its own: the event loop goes on and the default thread pool
stays free while the other machine takes its time. Used by `peer_board.py`, `screen_follow.py` and `peer_gate.py`,
and `connect` by `peer_stream.py`.

The answer is asked for compressed, since a conversation's history is some MB of JSON, and is handed back unpacked.

A request is sent once. Whether it may have arrived is told apart by the exception: `PeerUnreachable` (no connection, so
nothing was sent) and `PeerUnconfirmed` (sent, and no answer came: a 502 is one too, since it is the word of the proxy in
front of a backend that is stopped or went away in the middle).
"""
from __future__ import annotations

import asyncio
import gzip
import http.client
import socket
import threading
import urllib.parse
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TypeVar

#: How long to wait for the connection: a machine that sleeps is told apart in seconds.
CONNECT_TIMEOUT_SEC = 3.0
#: How long to wait for the answer of a door that only reads.
READ_TIMEOUT_SEC = 10.0
#: How long to wait for the answer of a send (= the other machine types it into a terminal before it answers).
SEND_TIMEOUT_SEC = 60.0
#: What the proxy of the other machine answers when its backend does not. No door that is passed on answers it itself.
BAD_GATEWAY = 502

_Result = TypeVar("_Result")


class PeerUnreachable(Exception):
    """The other machine could not be connected to: the request was never sent."""


class PeerUnconfirmed(Exception):
    """The request was sent and no answer came: it may have arrived."""


@dataclass(frozen=True)
class PeerAnswer:
    """What the other machine answered."""

    status: int
    headers: list[tuple[str, str]]
    body: bytes


def connect(url: str) -> tuple[http.client.HTTPConnection, str]:
    """An open connection to the backend at `url`, and the path its address puts before every door's path."""
    parts = urllib.parse.urlsplit(url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    try:
        connection = kind(parts.hostname or "", parts.port, timeout=CONNECT_TIMEOUT_SEC)
        connection.connect()
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise PeerUnreachable(str(error)) from error
    return connection, parts.path.rstrip("/")


class _Cut:
    """What cuts a request off from the loop's side: at once when it is connected, else as soon as it is."""

    def __init__(self) -> None:
        self._is_cut = threading.Event()
        self._socket: socket.socket | None = None

    def hold(self, connected: socket.socket) -> None:
        self._socket = connected
        if self._is_cut.is_set():
            shut(connected)

    def cut(self) -> None:
        self._is_cut.set()
        if self._socket is not None:
            shut(self._socket)


def shut(connected: socket.socket) -> None:
    """Wake a thread blocked on the socket: its read ends at once."""
    try:
        # the plain socket's own shutdown: it leaves a TLS object as it is
        socket.socket.shutdown(connected, socket.SHUT_RDWR)
    except OSError:  # benign: already closed, so no thread is blocked on it
        pass


def _send_once(url: str, method: str, target: str, headers: Iterable[tuple[str, str]], body: bytes | None,
               timeout_sec: float, cut: _Cut) -> PeerAnswer:
    connection, prefix = connect(url)
    try:
        connection.sock.settimeout(timeout_sec)
        cut.hold(connection.sock)
        connection.request(method, prefix + target, body=body, headers={**dict(headers), "accept-encoding": "gzip"})
        response = connection.getresponse()
        answered = response.read()
        if (response.getheader("content-encoding") or "").lower() == "gzip":
            answered = gzip.decompress(answered)
        answer = PeerAnswer(response.status, response.getheaders(), answered)
    except (OSError, EOFError, ValueError, zlib.error, http.client.HTTPException) as error:
        raise PeerUnconfirmed(str(error)) from error
    finally:
        connection.close()
    if answer.status == BAD_GATEWAY:
        raise PeerUnconfirmed("the proxy of the machine got no answer from its backend")
    return answer


async def _on_own_thread(work: Callable[[], _Result]) -> _Result:
    """The result of `work`, run on a thread made for it."""
    loop = asyncio.get_running_loop()
    done: asyncio.Future = loop.create_future()

    def settle(result: _Result | None, error: BaseException | None) -> None:
        if done.done():
            return
        if error is None:
            done.set_result(result)
        else:
            done.set_exception(error)

    def run() -> None:
        try:
            result, error = work(), None
        except Exception as raised:  # handed to the caller, which is on the loop
            result, error = None, raised
        try:
            loop.call_soon_threadsafe(settle, result, error)
        except RuntimeError:  # benign: the loop is closed, so nobody waits
            pass

    threading.Thread(target=run, name="peer-call", daemon=True).start()
    return await done


async def ask(url: str, method: str, target: str, *, headers: Iterable[tuple[str, str]] = (),
              body: bytes | None = None, timeout_sec: float = READ_TIMEOUT_SEC,
              is_cut_with_caller: bool = False) -> PeerAnswer:
    """Send one request to the backend at `url` and wait for its answer.

    target (str): the path and query, already encoded
    is_cut_with_caller (bool): cut the connection when the caller is cancelled, for what matters to nobody else. A
        send is not cut: it goes on to its one end
    """
    cut = _Cut()
    try:
        return await _on_own_thread(lambda: _send_once(url, method, target, headers, body, timeout_sec, cut))
    except asyncio.CancelledError:
        if is_cut_with_caller:
            cut.cut()
        raise
