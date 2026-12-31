"""A WebSocket of a tab of another machine (its terminal), joined to the same door of that machine: every text and binary
frame crosses both ways, and when one side closes the other is closed too. Called by `peer_gate.py`, which has already
judged that the screen may.

What waits in between is bounded: each direction passes one frame on before it takes the next, and only
`MAX_QUEUED_FRAMES` of at most `MAX_FRAME_BYTES` are read ahead from the other machine.

The other machine's own end of the terminal (a normal close, or a code of its own, after the frame that says why) is
passed on as it is. Any other end means the machine was lost: the screen gets an `error` frame that says so, then a
close with `LOST_CODE`, and connects again as after any end.
"""
from __future__ import annotations

import asyncio
import json
import logging

from starlette.types import Receive, Send
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from backend.peer_tabs.peer_http import READ_TIMEOUT_SEC

logger = logging.getLogger(__name__)

#: The largest frame taken from the other machine (a whole screen of the terminal is far below it).
MAX_FRAME_BYTES = 4 * 1024 * 1024
#: How many frames are read ahead of what the screen has taken.
MAX_QUEUED_FRAMES = 16
#: How long a close waits for the other side to answer it.
CLOSE_TIMEOUT_SEC = 3.0
#: "Try again later": what the screen's socket is closed with when the other machine is lost.
LOST_CODE = 1013
NORMAL_CLOSE = 1000
#: The codes an application gives a meaning of its own.
OWN_CODES = range(4000, 5000)


async def relay(url: str, target: str, receive: Receive, send: Send, *, lost_reason: str, lost_message: str) -> bool:
    """Join the screen's socket to the door `target` of the backend at `url` until either side ends.

    lost_reason (str): the close reason the screen gets when the other machine is lost
    lost_message (str): the sentence of the `error` frame before it
    → False when the other machine could not be connected to or was lost
    """
    if (await receive())["type"] != "websocket.connect":
        return True
    try:
        far = await connect("ws" + url.removeprefix("http").rstrip("/") + target, open_timeout=READ_TIMEOUT_SEC,
                            close_timeout=CLOSE_TIMEOUT_SEC, max_size=MAX_FRAME_BYTES, max_queue=MAX_QUEUED_FRAMES,
                            proxy=None, user_agent_header=None)
    except (OSError, TimeoutError, WebSocketException) as error:
        logger.warning("peer socket: %s could not be connected to: %s", url, error)
        await send({"type": "websocket.accept"})
        await _close_as_lost(send, lost_reason, lost_message)
        return False
    try:
        await send({"type": "websocket.accept"})
        down = asyncio.create_task(_to_screen(far, send))
        up = asyncio.create_task(_to_peer(receive, far))
        try:
            await asyncio.wait({down, up}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (down, up):
                task.cancel()
            is_far_ended, _ = await asyncio.gather(down, up, return_exceptions=True)
        if is_far_ended is not True:  # the screen left
            return True
        code = far.close_code
        if code == NORMAL_CLOSE or code in OWN_CODES:
            await _close(send, code, far.close_reason or "")
            return True
        logger.warning("peer socket: %s was lost: %s", url, code)
        await _close_as_lost(send, lost_reason, lost_message)
        return False
    finally:
        try:
            await far.close()
        finally:
            # a stop that lands while the close waits for its answer would leave the socket open, and the other machine
            # would go on holding the terminal for it; after a close that ended this does nothing
            far.transport.abort()


async def _to_screen(far: ClientConnection, send: Send) -> bool:
    """Pass what the other machine says on to the screen. → True when the other machine ended, False when the screen
    takes no more."""
    try:
        async for frame in far:
            kind = "text" if isinstance(frame, str) else "bytes"
            try:
                await send({"type": "websocket.send", kind: frame})
            except (OSError, RuntimeError, ConnectionClosed):  # benign: the screen is gone
                return False
    except ConnectionClosed:  # benign: how it ended is read from its close code
        pass
    return True


async def _to_peer(receive: Receive, far: ClientConnection) -> None:
    """Pass what the screen types and asks on to the other machine, until the screen leaves."""
    while (message := await receive())["type"] != "websocket.disconnect":
        frame = message.get("bytes") or message.get("text")
        if frame is None:
            continue
        try:
            await far.send(frame)
        except ConnectionClosed:  # benign: the other direction sees the end and tells the screen
            pass


async def _close(send: Send, code: int, reason: str) -> None:
    try:
        await send({"type": "websocket.close", "code": code, "reason": reason})
    except (OSError, RuntimeError):  # benign: the screen is gone already
        pass


async def _close_as_lost(send: Send, reason: str, message: str) -> None:
    try:
        await send({"type": "websocket.send", "text": json.dumps({"type": "error", "message": message},
                                                                ensure_ascii=False)})
    except (OSError, RuntimeError):  # benign: the screen is gone already
        return
    await _close(send, LOST_CODE, reason)
