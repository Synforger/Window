"""The files of a tab of another machine: its tree, reading, saving, writing and its pages, asked of that machine."""
import json
import socket
import threading

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.peer_tabs import peer_download
from backend.peer_tabs.peer_http import PeerUnconfirmed
from backend.routes.files import VIEW_CSP
from backend.tests.async_run import run
from backend.tests.peer_tabs.conftest import SCREEN, TIER_TAB, learn, peer_threads, until

JSON_TYPE = {"content-type": "application/json"}
PAGE = f"/file/peer-view/{TIER_TAB}/srv/there/a%20b/index.html"


@pytest.fixture
def screen(peers):
    learn()
    peers.home.received.clear()
    return TestClient(app, client=SCREEN)


def _asked(peers) -> list[tuple[str, str, str]]:
    return [(request.method, request.path, request.query) for request in peers.home.doors()]


def test_the_tree_and_a_write_go_to_the_tabs_machine_with_the_path(screen, peers):
    assert screen.get("/files/tree", params={"path": "~/a", "session_id": TIER_TAB}).status_code == 200
    body = {"path": "~/a/x.md", "content": "new"}
    assert screen.put("/file", params={"session_id": TIER_TAB}, json=body).status_code == 200
    assert _asked(peers) == [("GET", "/files/tree", f"path=~%2Fa&session_id={TIER_TAB}"),
                             ("PUT", "/file", f"session_id={TIER_TAB}")]
    assert json.loads(peers.home.doors()[-1].body) == body


def test_the_machines_refusal_of_a_path_is_the_answer(screen, peers):
    peers.home.replies[("PUT", "/file")] = (403, JSON_TYPE, b'{"detail": "Access denied"}')
    response = screen.put("/file", params={"session_id": TIER_TAB}, json={"path": "~/.ssh/x", "content": ""})
    assert (response.status_code, response.json()) == (403, {"detail": "Access denied"})


def test_a_saved_file_comes_in_pieces_byte_for_byte(screen, peers, monkeypatch):
    monkeypatch.setattr(peer_download, "CHUNK_BYTES", 1000)
    monkeypatch.setattr(peer_download, "CHUNKS_AHEAD", 2)
    content = bytes(range(256)) * 400
    headers = {"content-type": "application/octet-stream", "content-disposition": 'attachment; filename="a.bin"',
               "set-cookie": "a=b"}
    peers.home.replies[("GET", "/file/download")] = (200, headers, content)
    response = screen.get("/file/download", params={"path": "~/渡す物/a.bin", "session_id": TIER_TAB})
    assert response.content == content
    assert response.headers["content-length"] == str(len(content))
    assert response.headers["content-disposition"] == 'attachment; filename="a.bin"'
    assert "set-cookie" not in response.headers and "content-security-policy" not in response.headers


def test_a_save_of_a_machine_that_is_gone_is_refused(screen, peers):
    peers.home.close()
    response = screen.get("/file/download", params={"path": "~/a", "session_id": TIER_TAB})
    assert (response.status_code, response.json()["detail"]["code"]) == (503, "peer_tab_unreachable")


def test_a_page_is_opened_at_its_full_path_on_the_tabs_machine(screen, peers):
    peers.home.replies[("GET", "/files/tree")] = (200, JSON_TYPE, b'{"path": "/srv/there/a b", "entries": []}')
    response = screen.get("/file/open", params={"path": "~/a b/index.html", "session_id": TIER_TAB},
                          follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == PAGE.removeprefix("/file/")
    assert _asked(peers) == [("GET", "/files/tree", f"path=~%2Fa+b&session_id={TIER_TAB}")]


def test_a_file_that_is_no_page_is_not_opened(screen, peers):
    response = screen.get("/file/open", params={"path": "~/a/x.py", "session_id": TIER_TAB})
    assert response.status_code == 415
    assert peers.home.doors() == []


def test_a_page_of_another_machine_is_shut_into_an_origin_of_its_own(screen, peers):
    headers = {"content-type": "text/html; charset=utf-8", "content-security-policy": "default-src *"}
    peers.home.replies[("GET", "/file/view/srv/there/a%20b/index.html")] = (200, headers, b"<p>there</p>")
    response = screen.get(PAGE, params={"page": "2", "v": "k"})
    assert response.text == "<p>there</p>"
    assert response.headers.get_list("content-security-policy") == [VIEW_CSP]
    assert VIEW_CSP.startswith("sandbox ") and "allow-same-origin" not in VIEW_CSP
    assert _asked(peers) == [("GET", "/file/view/srv/there/a%20b/index.html", "page=2&v=k")]


def test_a_program_here_gets_no_page_of_another_machine(peers):
    learn()
    peers.home.received.clear()
    response = TestClient(app).get(PAGE)
    assert (response.status_code, response.json()["detail"]["code"]) == (403, "peer_tab_screen_only")
    assert peers.home.doors() == []


def test_a_path_that_climbs_out_of_the_pages_is_not_asked_for(screen, peers):
    response = screen.get(f"/file/peer-view/{TIER_TAB}/a/%2e%2e/%2e%2e/settings")
    assert response.status_code == 404
    assert peers.home.doors() == []


def test_an_answer_that_stops_before_its_end_is_not_taken_as_whole():
    server = socket.create_server(("127.0.0.1", 0))

    def answer() -> None:
        connection, _ = server.accept()
        with connection:
            connection.recv(65536)
            connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nonly ten b")

    threading.Thread(target=answer, daemon=True).start()

    async def look() -> None:
        url = f"http://127.0.0.1:{server.getsockname()[1]}"
        with peer_download.PeerDownload(url, "/file/download", headers=(), timeout_sec=5.0) as download:
            assert (await download.head())[0] == 200
            with pytest.raises(PeerUnconfirmed):
                async for _ in download.chunks():
                    pass

    with server:
        run(look())


def test_leaving_a_download_half_way_ends_its_reader(peers, monkeypatch):
    monkeypatch.setattr(peer_download, "CHUNK_BYTES", 100)
    monkeypatch.setattr(peer_download, "CHUNKS_AHEAD", 1)
    peers.home.replies[("GET", "/file/download")] = (200, {"content-type": "application/octet-stream"}, b"x" * 100_000)
    before = set(peer_threads())

    async def look() -> None:
        with peer_download.PeerDownload(peers.home.url, "/file/download", headers=(), timeout_sec=5.0) as download:
            await download.head()
            await anext(download.chunks())
        await until(lambda: not set(peer_threads()) - before)

    run(look())
