"""The favorites of a tab of another machine are that machine's list: nothing of one list is written into the other."""
import json

import pytest
from fastapi.testclient import TestClient

import backend._common.paths as paths
from backend.main import app
from backend.tests.peer_tabs.conftest import SCREEN, TIER_TAB, learn

JSON_TYPE = {"content-type": "application/json"}
THERE = b'{"favorites": [{"path": "/srv/there/a", "name": "a", "is_dir": false}]}'
OF_TAB = {"session_id": TIER_TAB}


@pytest.fixture
def screen(peers):
    learn()
    peers.home.received.clear()
    for method in ("GET", "POST", "DELETE"):
        peers.home.replies[(method, "/favorites")] = (200, JSON_TYPE, THERE)
    return TestClient(app, client=SCREEN)


@pytest.fixture
def here(tmp_path, monkeypatch):
    """This machine's list, with one line in it."""
    path = tmp_path / "favorites.txt"
    path.write_text("/srv/here/kept\n", encoding="utf-8")
    monkeypatch.setattr(paths, "FAVORITES_PATH", path)
    return path


def _asked(peers) -> list[tuple[str, str, str]]:
    return [(request.method, request.path, request.query) for request in peers.home.doors()]


def test_the_list_of_a_peer_tab_is_read_and_written_on_its_machine_alone(screen, peers, here):
    assert screen.get("/favorites", params=OF_TAB).json() == json.loads(THERE)
    assert screen.post("/favorites", params=OF_TAB, json={"path": "/srv/there/a"}).status_code == 200
    assert screen.delete("/favorites", params={"path": "/srv/there/a", **OF_TAB}).status_code == 200
    assert _asked(peers) == [("GET", "/favorites", f"session_id={TIER_TAB}"),
                             ("POST", "/favorites", f"session_id={TIER_TAB}"),
                             ("DELETE", "/favorites", f"path=%2Fsrv%2Fthere%2Fa&session_id={TIER_TAB}")]
    assert json.loads(peers.home.doors()[1].body) == {"path": "/srv/there/a"}
    assert here.read_text(encoding="utf-8") == "/srv/here/kept\n"


def test_the_list_of_this_machine_is_written_here_alone(screen, peers, here):
    assert screen.post("/favorites", json={"path": "/srv/here/b"}).status_code == 200
    assert screen.delete("/favorites", params={"path": "/srv/here/kept"}).status_code == 200
    assert [entry["path"] for entry in screen.get("/favorites").json()["favorites"]] == ["/srv/here/b"]
    assert _asked(peers) == []


def test_a_change_for_a_machine_that_is_gone_is_written_nowhere(screen, peers, here):
    peers.home.close()
    response = screen.post("/favorites", params=OF_TAB, json={"path": "/srv/there/a"})
    assert (response.status_code, response.json()["detail"]["code"]) == (503, "peer_tab_unreachable")
    assert here.read_text(encoding="utf-8") == "/srv/here/kept\n"


def test_a_tab_that_is_no_longer_listed_does_not_fall_back_to_this_machines_list(screen, peers, here):
    gone = {"session_id": "ses_dddddddddddd"}
    assert screen.post("/favorites", params=gone, json={"path": "/srv/there/a"}).status_code == 404
    assert screen.delete("/favorites", params={"path": "/srv/here/kept", **gone}).status_code == 404
    assert screen.get("/favorites", params=gone).status_code == 404
    assert here.read_text(encoding="utf-8") == "/srv/here/kept\n"


@pytest.mark.parametrize("method", ["get", "post", "delete"])
def test_a_program_of_this_machine_does_not_reach_the_other_machines_list(screen, peers, here, method):
    program = TestClient(app)
    params = {"path": "/srv/there/a", **OF_TAB}
    body = {"json": {"path": "/srv/there/a"}} if method == "post" else {}
    response = getattr(program, method)("/favorites", params=params, **body)
    assert (response.status_code, response.json()["detail"]["code"]) == (403, "peer_tab_screen_only")
    assert _asked(peers) == []
    assert here.read_text(encoding="utf-8") == "/srv/here/kept\n"
