"""The lines of the request log, as a real uvicorn writes them behind the timing and the compression."""
from __future__ import annotations

import asyncio
import io
import logging
import re
import threading
import time
import urllib.error
import urllib.request

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from backend._internal import compression
from backend.observability import server_timing
from backend.observability.head_time_formatter import HeadTimeFormatter

AFTER_HEAD_SEC = 0.5
ENDS_WITH_HEAD = re.compile(r'" (\d{3}) head=(\d+\.\d)ms$')


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/small")
    def small() -> dict:
        return {"ok": True}

    @app.get("/large")
    def large() -> dict:
        return {"text": "x" * 4096}

    @app.get("/stream")
    async def stream() -> StreamingResponse:
        async def chunks():
            yield b"first\n"
            await asyncio.sleep(AFTER_HEAD_SEC)
            yield b"last\n"

        return StreamingResponse(chunks(), media_type="text/event-stream")

    @app.get("/broken")
    def broken() -> None:
        raise RuntimeError("nobody handles this")

    server_timing.install(app)
    compression.install(app)  # outside the timing, as in backend.main: it holds the head of a JSON reply back
    return app


@pytest.fixture
def served():
    """A uvicorn on a free port, and the lines its request log wrote."""
    lines = io.StringIO()
    handler = logging.StreamHandler(lines)
    handler.setFormatter(HeadTimeFormatter("%(message)s"))
    access = logging.getLogger("uvicorn.access")
    kept = (access.handlers[:], access.propagate, access.level)
    access.handlers[:], access.propagate = [handler], False
    access.setLevel(logging.INFO)
    server = uvicorn.Server(uvicorn.Config(_app(), host="127.0.0.1", port=0, lifespan="off", log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}", lines
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        access.handlers[:], access.propagate = kept[0], kept[1]
        access.setLevel(kept[2])


def _get(url: str) -> tuple[int, str | None]:
    request = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(request, timeout=5) as reply:
            reply.read()
            return reply.status, reply.headers.get("content-encoding")
    except urllib.error.HTTPError as error:
        return error.code, None


@pytest.mark.parametrize("path, encoding", [("/small", None), ("/large", "gzip")])
def test_a_json_reply_has_its_time_on_the_line(served, path, encoding):
    base, lines = served
    assert _get(base + path) == (200, encoding)
    (line,) = lines.getvalue().splitlines()
    assert f'"GET {path} HTTP/1.1' in line
    assert ENDS_WITH_HEAD.search(line)


def test_a_stream_counts_only_up_to_the_head_of_its_reply(served):
    base, lines = served
    started = time.perf_counter()
    _get(base + "/stream")
    whole_ms = (time.perf_counter() - started) * 1000.0
    (line,) = lines.getvalue().splitlines()
    head_ms = float(ENDS_WITH_HEAD.search(line).group(2))
    assert head_ms < whole_ms - AFTER_HEAD_SEC * 1000.0 * 0.8


def test_a_reply_that_did_not_pass_the_timing_keeps_its_line(served):
    base, lines = served
    assert _get(base + "/broken")[0] == 500
    (line,) = lines.getvalue().splitlines()
    assert line.endswith('" 500')


def test_the_request_log_of_the_backend_uses_it():
    from backend import main

    main.setup_uvicorn_access_log()
    (handler,) = logging.getLogger("uvicorn.access").handlers
    assert isinstance(handler.formatter, HeadTimeFormatter)
