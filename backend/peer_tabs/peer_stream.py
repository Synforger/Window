"""One `GET /stream/unified` of another machine's backend, held open for as long as it is wanted: its frames are handed
to the event loop, and a cut or silent stream is opened again after a growing wait. Used by `peer_board.py` (the marks
of the tabs) and `screen_follow.py` (the conversation a screen reads).
"""
from __future__ import annotations

import asyncio
import json
import logging
import socket
import threading
from collections.abc import Callable

from backend.peer_tabs.peer_http import connect, shut

logger = logging.getLogger(__name__)

#: A stream that says nothing for this long is taken as cut (the backend beats every 25 s).
SILENCE_SEC = 65.0
#: The wait before the stream is opened again: it doubles from the first to the second while nothing comes.
RETRY_MIN_SEC = 1.0
RETRY_MAX_SEC = 30.0
THREAD_NAME = "peer-stream"


class PeerStream:
    """A stream of the backend at `url`. `path()` gives the path and query of each opening, `on_frame` gets every frame
    and `on_down` is told each time the stream ends by itself; all three are called on the event loop."""

    def __init__(self, url: str, path: Callable[[], str], *, on_frame: Callable[[dict], None],
                 on_down: Callable[[], None]) -> None:
        self._url = url
        self._path = path
        self._on_frame = on_frame
        self._on_down = on_down
        self._task: asyncio.Task | None = None
        self._attempt: _Attempt | None = None
        self._is_closed = False

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    def restart(self) -> None:
        """Cut the stream now, so that it is opened again with what `path()` says then."""
        if self._attempt is not None:
            self._attempt.stop()

    def close(self) -> None:
        """End the stream for good: its connection is cut, so its thread ends at once."""
        self._is_closed = True
        self.restart()
        if self._task is not None:
            self._task.cancel()

    async def _run(self) -> None:
        wait = RETRY_MIN_SEC
        while not self._is_closed:
            attempt = self._attempt = _Attempt(self._url, self._path(), self._take)
            await attempt.run()
            if self._is_closed:
                return
            self._on_down()
            if attempt.has_heard:
                wait = RETRY_MIN_SEC
            await asyncio.sleep(wait)
            wait = min(wait * 2, RETRY_MAX_SEC)

    def _take(self, frame: dict) -> None:
        if not self._is_closed:
            self._on_frame(frame)


class _Attempt:
    """One connection of a stream, read on a thread of its own until it ends or is stopped."""

    def __init__(self, url: str, path: str, on_frame: Callable[[dict], None]) -> None:
        self._url = url
        self._path = path
        self._on_frame = on_frame
        self._loop = asyncio.get_running_loop()
        self._done: asyncio.Future = self._loop.create_future()
        self._is_stopped = threading.Event()
        self._socket: socket.socket | None = None
        #: Whether a frame came: the next wait starts small again.
        self.has_heard = False

    async def run(self) -> None:
        threading.Thread(target=self._read, name=THREAD_NAME, daemon=True).start()
        await self._done

    def stop(self) -> None:
        self._is_stopped.set()
        if self._socket is not None:
            shut(self._socket)

    def _read(self) -> None:
        connection = None
        try:
            connection, prefix = connect(self._url)
            self._socket = connection.sock
            if self._is_stopped.is_set():
                return
            self._socket.settimeout(SILENCE_SEC)
            connection.request("GET", prefix + self._path, headers={"Accept": "text/event-stream"})
            with connection.getresponse() as response:
                if response.status != 200:
                    logger.warning("peer stream: %s answered %s", self._url, response.status)
                    return
                while not self._is_stopped.is_set():
                    line = response.readline()
                    if not line:
                        return
                    self._hand_over(line)
        except Exception as error:  # any way a stream ends is the same: it is opened again
            logger.debug("peer stream: %s ended: %s", self._url, error)
        finally:
            if connection is not None:
                connection.close()
            self._post(self._settle)

    def _hand_over(self, line: bytes) -> None:
        if not line.startswith(b"data:"):
            return
        try:
            frame = json.loads(line[len(b"data:"):])
        except ValueError:
            return
        if isinstance(frame, dict):
            self.has_heard = True
            self._post(self._on_frame, frame)

    def _post(self, callback: Callable[..., None], *arguments: object) -> None:
        try:
            self._loop.call_soon_threadsafe(callback, *arguments)
        except RuntimeError:  # benign: the loop is closed, so nobody listens
            pass

    def _settle(self) -> None:
        if not self._done.done():
            self._done.set_result(None)
