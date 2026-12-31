"""The other machine, for the tests of the peer tabs: a small HTTP server on a free port that answers the tab list,
holds `/stream/unified` streams open (chunked, as the backend sends them) and records every other request."""
from __future__ import annotations

import json
import queue
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

_END = object()


@dataclass
class Received:
    method: str
    path: str
    query: str
    headers: dict[str, str]
    body: bytes


class Stream:
    """One open stream: what its query asked for, and the frames to write."""

    def __init__(self, query: dict[str, str]) -> None:
        self.query = query
        self.conn = query.get("conn", "")
        self.frames: queue.Queue = queue.Queue()

    @property
    def offsets(self) -> dict[str, int | None]:
        out: dict[str, int | None] = {}
        for entry in filter(None, self.query.get("jsonl", "").split(",")):
            tab, _, offset = entry.partition(":")
            out[tab] = int(offset) if offset else None
        return out

    def push(self, frame: dict) -> None:
        self.frames.put(frame)

    def cut(self) -> None:
        self.frames.put(_END)


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: object, client_address: object) -> None:
        """Print an error of an answer, but not a caller that hung up: the trace would land in the output of the test that runs by then."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class FakePeer:
    def __init__(self) -> None:
        #: What `GET /sessions` answers.
        self.sessions: list[dict] = []
        #: Every request but the tab list and the streams.
        self.received: list[Received] = []
        #: `(method, path)` → `(status, headers, body)`; any other request is answered `{"ok": true}`.
        self.replies: dict[tuple[str, str], tuple[int, dict[str, str], bytes]] = {}
        #: The paths a request is read on and then dropped with no answer.
        self.silent: set[str] = set()
        #: Every request is held this long before it is answered.
        self.delay_sec = 0.0
        self.list_reads = 0
        #: Every stream opened, closed ones too.
        self.streams: list[Stream] = []
        self.open_streams: set[Stream] = set()
        self.on_stream: Callable[[Stream], None] = lambda stream: None
        self._is_closed = threading.Event()
        peer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *arguments: object) -> None:
                pass

            def do_GET(self) -> None:
                peer._serve(self)

            do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_GET

        self._server = _Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()

    def jsonl_streams(self) -> list[Stream]:
        return [stream for stream in self.streams if "jsonl" in stream.query]

    def status_streams(self) -> list[Stream]:
        return [stream for stream in self.streams if "jsonl" not in stream.query]

    def controls(self) -> list[tuple[str, dict]]:
        """`(conn id, body)` of every control operation."""
        return [(request.path.split("/")[3], json.loads(request.body)) for request in self.received
                if request.path.startswith("/stream/unified/")]

    def doors(self) -> list[Received]:
        """What was asked of the doors other than the stream's control."""
        return [request for request in self.received if not request.path.startswith("/stream/")]

    def close(self) -> None:
        """Stop listening: a later connection is refused."""
        if self._is_closed.is_set():
            return
        self._is_closed.set()
        for stream in list(self.open_streams):
            stream.cut()
        self._server.shutdown()
        self._server.server_close()

    def _serve(self, handler: BaseHTTPRequestHandler) -> None:
        parts = urlsplit(handler.path)
        body = handler.rfile.read(int(handler.headers.get("content-length") or 0))
        handler.close_connection = True
        if self.delay_sec:
            time.sleep(self.delay_sec)
        if handler.command == "GET" and parts.path == "/stream/unified":
            self._stream(handler, {name: values[0] for name, values in parse_qs(parts.query).items()})
            return
        if handler.command == "GET" and parts.path == "/sessions":
            self.list_reads += 1
            self._reply(handler, 200, {"content-type": "application/json"}, json.dumps(self.sessions).encode())
            return
        headers = {name.lower(): value for name, value in handler.headers.items()}
        self.received.append(Received(handler.command, parts.path, parts.query, headers, body))
        if parts.path in self.silent:
            return
        reply = self.replies.get((handler.command, parts.path),
                                 (200, {"content-type": "application/json"}, b'{"ok": true}'))
        self._reply(handler, *reply)

    @staticmethod
    def _reply(handler: BaseHTTPRequestHandler, status: int, headers: dict[str, str], body: bytes) -> None:
        handler.send_response(status)
        for name, value in headers.items():
            handler.send_header(name, value)
        handler.send_header("content-length", str(len(body)))
        handler.send_header("connection", "close")
        handler.end_headers()
        if handler.command != "HEAD":
            handler.wfile.write(body)

    def _stream(self, handler: BaseHTTPRequestHandler, query: dict[str, str]) -> None:
        stream = Stream(query)
        handler.send_response(200)
        handler.send_header("content-type", "text/event-stream")
        handler.send_header("transfer-encoding", "chunked")
        handler.end_headers()
        stream.push({"ch": "sys", "type": "hello", "conn": stream.conn})
        self.streams.append(stream)
        self.open_streams.add(stream)
        try:
            self.on_stream(stream)
            while not self._is_closed.is_set():
                try:
                    frame = stream.frames.get(timeout=0.02)
                except queue.Empty:
                    # a comment line: writing it shows whether the other side is still there
                    self._chunk(handler, b":\n")
                    continue
                if frame is _END:
                    return
                self._chunk(handler, f"data: {json.dumps(frame)}\n\n".encode())
        except OSError:
            pass
        finally:
            self.open_streams.discard(stream)

    @staticmethod
    def _chunk(handler: BaseHTTPRequestHandler, data: bytes) -> None:
        handler.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
        handler.wfile.flush()
