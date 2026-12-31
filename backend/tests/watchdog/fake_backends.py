"""Stand-ins for the backend's door: one that answers `/healthz` with a status, one that takes a connection and never answers, and a port nobody listens on."""
from __future__ import annotations

import socket
import threading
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
