"""Every door of the app, asked for a tab of another machine: what is passed on, what is refused and what the other
machine receives."""
import json

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.main import app
from backend.observability.operator_door_alert import OperatorDoorAlert
from backend.peer_tabs.door_table import DOORS, open_door
from backend.tests.peer_tabs.conftest import SCREEN, TIER_TAB, learn

TAB_PARAMETERS = ("{session_id}", "{sid}")
LOCAL_TAB = "ses_dddddddddddd"


@pytest.fixture
def screen(peers):
    learn()
    peers.home.received.clear()
    return TestClient(app, client=SCREEN)


@pytest.fixture
def program(screen):
    return TestClient(app)


def _tab_routes():
    """`(method, path)` of every route of the app that takes a tab's id, for the other machine's tab."""
    for route in iter_route_contexts(app.router.routes):
        template = route.path_format or ""
        if not any(name in template for name in TAB_PARAMETERS):
            continue
        path = template
        for name in TAB_PARAMETERS:
            path = path.replace(name, TIER_TAB)
        while "{" in path:
            path = path[:path.index("{")] + "x" + path[path.index("}") + 1:]
        for method in route.methods or ["WS"]:
            yield method, path


def _code(response) -> str:
    return response.json()["detail"]["code"]


def _close_reason(client: TestClient, path: str) -> str:
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect(path):
            pass
    return closed.value.reason


def test_every_route_of_a_tab_that_the_table_lacks_is_refused_and_nothing_is_sent(screen, peers):
    refused = []
    for method, path in _tab_routes():
        if open_door(method, path, TIER_TAB) is not None:
            continue
        if method == "WS":
            assert _close_reason(screen, path) == "peer_tab_not_here"
        else:
            response = screen.request(method, path, json={})
            assert (response.status_code, _code(response)) == (409, "peer_tab_not_here"), (method, path)
        refused.append((method, path))
    assert ("POST", f"/sessions/{TIER_TAB}/rollover") in refused
    assert ("POST", f"/sessions/{TIER_TAB}/children/x/sleep") in refused
    assert ("POST", f"/sessions/{TIER_TAB}/voice/conversation") in refused
    assert peers.home.doors() == []


@pytest.mark.parametrize("method,path", [
    ("POST", "/file/os-open"), ("GET", "/task-transcript"), ("GET", "/file/view/x"), ("GET", "/capacity"),
    ("POST", "/pty/ses_dddddddddddd/send")])
def test_the_tab_in_the_query_of_another_door_is_refused(screen, peers, method, path):
    response = screen.request(method, path, params={"session_id": TIER_TAB, "path": "~/x"}, json={})
    assert (response.status_code, _code(response)) == (409, "peer_tab_not_here")
    assert peers.home.doors() == []


def test_every_open_door_refuses_a_program_on_this_machine(program, peers):
    for door in (door for door in DOORS if door.method != "WS"):
        path = door.template.replace("{sid}", TIER_TAB).replace("{run_id}", "x").replace("{agent_id}", "x").replace("{path:path}", "x")
        params = {"session_id": TIER_TAB, "path": "~/x"} if door.is_named_by_query else None
        params = {"peer": "home"} if door.is_named_by_peer else params
        response = program.request(door.method, path, params=params, json={},
                                   headers={"X-Cpc-Program": "voice-call", "Origin": "http://testserver"})
        assert (response.status_code, _code(response)) == (403, "peer_tab_screen_only"), (door.method, path)
    assert _close_reason(program, f"/ws/pty/{TIER_TAB}") == "peer_tab_screen_only"
    assert peers.home.doors() == []


def test_a_request_handed_on_by_tailscale_serve_from_this_address_is_the_screens(program, peers):
    response = program.post(f"/sessions/{TIER_TAB}/seen", headers={"X-Forwarded-Host": "company.example"})
    assert response.status_code == 200
    assert [request.path for request in peers.home.doors()] == [f"/sessions/{TIER_TAB}/seen"]


def test_history_and_the_other_doors_answer_with_what_the_machine_answered(screen, peers):
    peers.home.replies[("GET", f"/jsonl/history/{TIER_TAB}")] = (
        200, {"content-type": "application/json", "set-cookie": "a=b"}, b'{"events": [], "pos": 7}')
    response = screen.get(f"/jsonl/history/{TIER_TAB}?before=90")
    assert response.json() == {"events": [], "pos": 7} and "set-cookie" not in response.headers
    for path in ("send-raw-key", "permission/answer"):
        assert screen.post(f"/pty/{TIER_TAB}/{path}", json={"key": "1"}).status_code == 200
    assert screen.post(f"/sessions/{TIER_TAB}/wake").status_code == 200
    assert [(r.method, r.path, r.query) for r in peers.home.doors()] == [
        ("GET", f"/jsonl/history/{TIER_TAB}", "before=90"),
        ("POST", f"/pty/{TIER_TAB}/send-raw-key", ""),
        ("POST", f"/pty/{TIER_TAB}/permission/answer", ""),
        ("POST", f"/sessions/{TIER_TAB}/wake", "")]


def test_a_send_crosses_without_the_window_or_who_the_screen_is(screen, peers):
    headers = {"Idempotency-Key": "k1", "Origin": "http://testserver", "Cookie": "a=b", "Authorization": "x"}
    body = {"text": "hello", "enter": True, "ide_window": "w1"}
    assert screen.post(f"/pty/{TIER_TAB}/send", json=body, headers=headers).status_code == 200
    (sent,) = peers.home.doors()
    assert json.loads(sent.body) == {"text": "hello", "enter": True}
    assert sent.headers["idempotency-key"] == "k1"
    assert not {"origin", "cookie", "authorization"} & set(sent.headers)


def test_a_send_with_files_crosses_with_its_files_and_without_the_window(screen, peers):
    picture = b"\x89PNG\r\n\x1a\n\x00\xff\r\n"
    response = screen.post(f"/pty/{TIER_TAB}/send-with-files", data={"text": "see", "ide_window": "w1"},
                           files=[("files", ("a.png", picture, "image/png"))])
    assert response.status_code == 200
    (sent,) = peers.home.doors()
    assert picture in sent.body and b'name="text"' in sent.body and b"ide_window" not in sent.body
    assert sent.headers["content-type"].startswith("multipart/form-data; boundary=")


def test_a_files_door_passes_the_path_and_the_tab(screen, peers):
    peers.home.replies[("GET", "/file/raw")] = (200, {"content-type": "image/png"}, b"\x89PNG")
    response = screen.get("/file/raw", params={"path": "~/a b.png", "session_id": TIER_TAB, "extra": "1"})
    assert response.content == b"\x89PNG" and response.headers["content-type"] == "image/png"
    (asked,) = peers.home.doors()
    assert asked.query == f"path=~%2Fa+b.png&session_id={TIER_TAB}"


def test_the_machines_own_errors_come_back_as_they_are(screen, peers):
    peers.home.replies[("POST", f"/pty/{TIER_TAB}/send")] = (
        409, {"content-type": "application/json"}, b'{"detail": {"code": "window_open"}}')
    response = screen.post(f"/pty/{TIER_TAB}/send", json={"text": "a"})
    assert (response.status_code, _code(response)) == (409, "window_open")


def test_a_send_with_no_answer_is_unconfirmed_and_is_sent_once(screen, peers):
    peers.home.silent.add(f"/pty/{TIER_TAB}/send")
    response = screen.post(f"/pty/{TIER_TAB}/send", json={"text": "a", "enter": True})
    assert (response.status_code, _code(response)) == (504, "peer_tab_unconfirmed")
    assert len(peers.home.doors()) == 1


def test_a_read_with_no_answer_is_unreachable(screen, peers):
    peers.home.silent.add(f"/jsonl/history/{TIER_TAB}")
    assert _code(screen.get(f"/jsonl/history/{TIER_TAB}")) == "peer_tab_unreachable"


def test_the_502_of_the_proxy_before_a_stopped_backend_counts_as_no_answer(screen, peers):
    bad_gateway = (502, {"content-type": "text/plain"}, b"")
    peers.home.replies[("POST", f"/pty/{TIER_TAB}/send")] = bad_gateway
    peers.home.replies[("GET", f"/jsonl/history/{TIER_TAB}")] = bad_gateway
    sent = screen.post(f"/pty/{TIER_TAB}/send", json={"text": "a"})
    assert (sent.status_code, _code(sent)) == (504, "peer_tab_unconfirmed")
    read = screen.get(f"/jsonl/history/{TIER_TAB}")
    assert (read.status_code, _code(read)) == (503, "peer_tab_unreachable")
    assert len(peers.home.doors()) == 2


def test_a_machine_that_is_gone_refuses_the_send_and_keeps_its_rows(screen, peers):
    peers.home.close()
    response = screen.post(f"/pty/{TIER_TAB}/send", json={"text": "a"})
    assert (response.status_code, _code(response)) == (503, "peer_tab_unreachable")
    rows = screen.get("/sessions", params={"peers": 1}).json()
    assert TIER_TAB in [row["id"] for row in rows]


def test_a_tab_of_this_machine_wins_over_one_of_the_same_id(screen, peers):
    peers.state.sessions_meta[TIER_TAB] = peers.state.SessionDef(id=TIER_TAB, agent_id="agent_a", title="here",
                                                                 created_at=0)
    peers.state.agent_status[TIER_TAB] = peers.state._make_agent_status("agent_a")
    assert screen.post(f"/sessions/{TIER_TAB}/seen").status_code == 200
    assert peers.home.doors() == []
    rows = screen.get("/sessions", params={"peers": 1}).json()
    assert [row.get("peer") for row in rows if row["id"] == TIER_TAB] == [None]


def test_a_folder_named_like_the_tab_is_a_file_of_this_machine(screen, peers):
    response = screen.get(f"/file/view/nowhere/pages/{TIER_TAB}/index.html")
    assert "peer_tab_" not in response.text
    assert peers.home.doors() == []


def test_a_refused_call_at_a_watched_door_is_told_as_one_for_a_local_tab(program, peers, monkeypatch):
    told = []
    monkeypatch.setattr(OperatorDoorAlert, "notify", lambda self, scope, **named: told.append(
        (named["method"], named["template"], named["declared_programs"])))
    for path in ("send", "send-with-files", "send-raw-key", "permission/answer"):
        program.post(f"/pty/{LOCAL_TAB}/{path}", json={})
        of_a_local_tab, told[:] = list(told), []
        assert program.post(f"/pty/{TIER_TAB}/{path}", json={}).status_code == 403
        assert [(method, template.replace("{session_id}", "{sid}"), programs)
                for method, template, programs in of_a_local_tab] == told, path
        assert len(told) == 1
        told.clear()
    _close_reason(program, f"/ws/pty/{TIER_TAB}")
    assert [(method, template) for method, template, _ in told] == [("WS", "/ws/pty/{sid}")]


def test_without_show_tabs_every_answer_is_as_before(peers):
    del peers.config.settings["agent_message_peers"]["home"]["show_tabs"]
    peers.config.write()
    screen = TestClient(app, client=SCREEN)
    assert screen.get("/sessions", params={"peers": 1}).json() == screen.get("/sessions").json()
    response = screen.get(f"/sessions/{TIER_TAB}/voice")
    assert (response.status_code, _code(response)) == (404, "voice_unknown_session")
    assert screen.post(f"/sessions/{TIER_TAB}/seen").status_code == 404
    assert screen.delete(f"/sessions/{TIER_TAB}").status_code == 404
    assert peers.home.received == [] and peers.home.list_reads == 0
