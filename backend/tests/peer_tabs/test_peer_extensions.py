"""The extensions of a tab of another machine: that machine's own, each with the address this screen opens it at."""
import json
import socket

import pytest
from fastapi.testclient import TestClient

from backend._generated import http_endpoints as http
from backend.main import app
from backend.tests.peer_tabs.conftest import NORMAL_TAB, SCREEN, TIER_TAB, learn

PEER_HOST = "home.example.test"
SCREEN_HOST = "work.example.ts.net"
TIER_URL = "https://apps.example.test:3457/"
COMMON_URL = "https://apps.example.test:3456/"


def _declared(ext_id: str, **fields: object) -> dict:
    """An extension as the other machine's `GET /extensions` writes it."""
    return {"id": ext_id, "title": ext_id.title(), "icon": "x", "path": f"/ext/{ext_id}/", "view": "band", **fields}


@pytest.fixture
def screen(peers, monkeypatch):
    """A screen of this machine, with the other machine known by a name of its own (a loopback address opens nothing)."""
    resolve = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, *rest, **named: resolve("127.0.0.1" if host == PEER_HOST else host, *rest, **named))
    peer = peers.config.settings["agent_message_peers"]["home"]
    peer["url"] = peers.home.url.replace("127.0.0.1", PEER_HOST)
    peers.config.settings["extensions"] = [{"id": "board", "urls": {"default": "https://mine.example.test/"}},
                                           {"id": "mine-only"}]
    peers.config.write()
    learn()
    peers.home.received.clear()
    return TestClient(app, client=SCREEN, headers={"host": SCREEN_HOST})


def _there(peers, *declared: dict, served: tuple[str, ...] = ()) -> None:
    """What the other machine declares, and which of its `/ext/<id>/` it serves."""
    body = json.dumps(list(declared)).encode()
    peers.home.replies[("GET", "/extensions")] = (200, {"content-type": "application/json"}, body)
    for item in declared:
        status = 200 if item["id"] in served else 404
        peers.home.replies[("HEAD", f"/ext/{item['id']}/")] = (status, {"content-type": "text/html"}, b"")


def _listed(screen, tab: str = TIER_TAB) -> dict[str, dict]:
    response = screen.get(f"/extensions?session_id={tab}")
    assert response.status_code == 200, response.text
    return {item["id"]: item for item in response.json()}


def test_the_tab_gets_the_other_machines_extensions_with_its_own_addresses_alone(screen, peers):
    _there(peers,
           _declared("board", view="page", url=COMMON_URL, tab_urls={TIER_TAB: TIER_URL, NORMAL_TAB: "https://n/"}),
           _declared("player", https_port=8444, local_url="http://127.0.0.1:8090/"),
           _declared("plain"), _declared("unserved"), served=("plain",))
    listed = _listed(screen)
    assert {ext_id: item["url"] for ext_id, item in listed.items()} == {
        "board": TIER_URL,
        "player": f"https://{PEER_HOST}:8444/ext/player/",
        "plain": peers.config.settings["agent_message_peers"]["home"]["url"] + "/ext/plain/",
    }
    assert listed["board"] == {"id": "board", "title": "Board", "icon": "x", "path": "/ext/board/", "view": "page",
                               "peer": "home", "url": TIER_URL}
    for item in listed.values():
        http.GetExtensionsResponseItem.model_validate(item)
    assert sorted((r.method, r.path, r.query) for r in peers.home.doors()) == [
        ("GET", "/extensions", ""), ("HEAD", "/ext/plain/", ""), ("HEAD", "/ext/unserved/", "")]
    assert _listed(screen, NORMAL_TAB)["board"]["url"] == "https://n/"


def test_a_tab_no_tier_address_covers_gets_the_one_for_every_tab(screen, peers):
    _there(peers, _declared("board", url=COMMON_URL, tab_urls={NORMAL_TAB: TIER_URL}))
    assert _listed(screen)["board"]["url"] == COMMON_URL


@pytest.mark.parametrize("address", [
    "http://127.0.0.1:8090/", "http://localhost/board/", "http://[::1]:8090/", "http://0.0.0.0/",
    f"https://{SCREEN_HOST}/ext/board/", f"https://{SCREEN_HOST}:8444/ext/board/", "javascript:alert(1)", "/ext/board/",
])
def test_no_address_of_this_machine_or_of_a_loopback_is_opened(screen, peers, address):
    _there(peers, _declared("board", url=address))
    assert _listed(screen)["board"]["url"] is None


def test_an_extension_with_a_port_of_its_own_never_gets_the_other_clients_origin(screen, peers):
    client = peers.config.settings["agent_message_peers"]["home"]["url"]
    _there(peers, _declared("player", https_port=8444, url=f"{client}/ext/player/"))
    assert _listed(screen)["player"]["url"] == f"https://{PEER_HOST}:8444/ext/player/"


def test_a_name_that_is_no_extension_id_is_left_out(screen, peers):
    _there(peers, _declared("../escape"), _declared("board", url=COMMON_URL))
    assert list(_listed(screen)) == ["board"]
    assert [r.path for r in peers.home.doors()] == ["/extensions"]


def test_a_machine_that_cannot_be_reached_gives_no_list_rather_than_an_empty_one(screen, peers):
    peers.home.close()
    response = screen.get(f"/extensions?session_id={TIER_TAB}")
    assert (response.status_code, response.json()["detail"]["code"]) == (503, "peer_tab_unreachable")


def test_a_program_on_this_machine_is_refused(screen, peers):
    refused = TestClient(app).get(f"/extensions?session_id={TIER_TAB}")
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "peer_tab_screen_only")
    assert peers.home.doors() == []


def test_a_tab_this_screen_does_not_know_is_not_given_this_machines_extensions(screen, peers):
    assert screen.get("/extensions?session_id=ses_eeeeeeeeeeee").status_code == 404
    assert [item["id"] for item in screen.get("/extensions").json()] == ["board", "mine-only"]
