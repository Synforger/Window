"""A `GET` of another machine's backend whose body is handed on as it comes, for what is too large to hold in memory
(a file that is saved, a page's video). Read on a thread of its own, which runs at most `CHUNKS_AHEAD` chunks ahead of
what was taken. Called by `peer_gate.py`.
"""
from __future__ import annotations

import asyncio
import http.client
import socket
import threading
from collections.abc import AsyncIterator, Iterable

from backend.peer_tabs.peer_http import BAD_GATEWAY, PeerUnconfirmed, PeerUnreachable, connect, shut

CHUNK_BYTES = 256 * 1024
CHUNKS_AHEAD = 8


class PeerDownload:
    """One answer of the backend at `url`. Use as a context: `head` waits for the status and headers, `chunks` then gives
    the body, and leaving the context cuts the connection, whether the body was taken to its end or not.

    `head` and `chunks` raise `PeerUnreachable` when nothing was sent and `PeerUnconfirmed` when the answer did not come
    or stopped before its end.
    """

    def __init__(self, url: str, target: str, *, headers: Iterable[tuple[str, str]], timeout_sec: float) -> None:
        self._url = url
        self._target = target
        self._headers = dict(headers)
        self._timeout_sec = timeout_sec
        self._loop = asyncio.get_running_loop()
        #: The status and headers, then the chunks, then b"" for the end; an exception where one of them failed.
        self._arrived: asyncio.Queue = asyncio.Queue()
        self._room = threading.Semaphore(CHUNKS_AHEAD)
        self._is_closed = threading.Event()
        self._socket: socket.socket | None = None

    def __enter__(self) -> "PeerDownload":
        threading.Thread(target=self._read, name="peer-call", daemon=True).start()
        return self

    def __exit__(self, *error: object) -> None:
        self.close()

    def close(self) -> None:
        self._is_closed.set()
        self._room.release()
        if self._socket is not None:
            shut(self._socket)

    async def head(self) -> tuple[int, list[tuple[str, str]]]:
        return await self._take()

    async def chunks(self) -> AsyncIterator[bytes]:
        while chunk := await self._take():
            self._room.release()
            yield chunk

    async def _take(self):
        item = await self._arrived.get()
        if isinstance(item, Exception):
            raise item
        return item

    def _read(self) -> None:
        connection = None
        try:
            connection, prefix = connect(self._url)
            self._socket = connection.sock
            if self._is_closed.is_set():
                return
            self._socket.settimeout(self._timeout_sec)
            connection.request("GET", prefix + self._target, headers=self._headers)
            response = connection.getresponse()
            if response.status == BAD_GATEWAY:
                raise PeerUnconfirmed("the proxy of the machine got no answer from its backend")
            self._post((response.status, response.getheaders()))
            while True:
                self._room.acquire()
                if self._is_closed.is_set():
                    return
                chunk = response.read1(CHUNK_BYTES)
                if not chunk and response.length:  # bytes of the announced length are still owed
                    raise PeerUnconfirmed("the answer stopped before its end")
                self._post(chunk)
                if not chunk:
                    return
        except (PeerUnreachable, PeerUnconfirmed) as error:
            self._post(error)
        except (OSError, ValueError, http.client.HTTPException) as error:
            self._post(PeerUnconfirmed(str(error)))
        finally:
            if connection is not None:
                connection.close()

    def _post(self, item: object) -> None:
        try:
            self._loop.call_soon_threadsafe(self._arrived.put_nowait, item)
        except RuntimeError:  # benign: the loop is closed, so nobody waits
            pass
