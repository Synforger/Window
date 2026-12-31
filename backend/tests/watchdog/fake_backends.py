"""Stand-ins for the backend's door: one that answers `/healthz` with a status, one that takes a connection and never answers, and a port nobody listens on."""
from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer


class _HealthzHandler(BaseHTTPRequestHandler):
    status = 200

    def do_GET(self) -> None:  # noqa: N802 (name set by http.server)
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, format: str, *args: object) -> None:
        return


@contextmanager
def answering_backend(status: int = 200) -> Iterator[str]:
    """The `/healthz` address of a server that answers `status`."""
    handler = type("_Handler", (_HealthzHandler,), {"status": status})
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/healthz"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@contextmanager
def silent_backend() -> Iterator[str]:
    """The address of a socket that takes connections (the system queues them) and never reads or answers."""
    with closing(socket.socket()) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        yield f"http://127.0.0.1:{listener.getsockname()[1]}/healthz"


def nobody_listening() -> str:
    """The address of a port that was free a moment ago, where a connection is refused."""
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"http://127.0.0.1:{port}/healthz"


@contextmanager
def backend_still_for(delay_sec: float) -> Iterator[str]:
    """The `/healthz` address of a backend that stands still for `delay_sec`: it takes connections and answers them
    only after that."""
    server = HTTPServer(("127.0.0.1", 0), type("_Handler", (_HealthzHandler,), {}))

    def come_back() -> None:
        time.sleep(delay_sec)
        server.serve_forever()

    thread = threading.Thread(target=come_back, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/healthz"
    finally:
        server.shutdown()  # waits for `serve_forever`, also one that has not begun yet
        server.server_close()
        thread.join()
