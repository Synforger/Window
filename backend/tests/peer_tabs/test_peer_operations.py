"""What a screen does to a tab of another machine besides writing to it: the same requests as for a tab of its own
reach the tab's machine, and the list here follows the answers at once."""
import json

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.peer_tabs import board
from backend.peer_tabs.door_table import DOORS, FORWARD
from backend.tests.peer_tabs.conftest import CHILD_TAB, SCREEN, TIER_TAB, learn, peer_row

FORK_TAB = "ses_eeeeeeeeeeee"
JSON_TYPE = {"content-type": "application/json"}


@pytest.fixture
def screen(peers):
    learn()
    peers.home.received.clear()
    return TestClient(app, client=SCREEN)


def _rows(screen) -> dict[str, dict]:
    return {row["id"]: row for row in screen.get("/sessions", params={"peers": 1}).json()}


def _answer(row: dict) -> tuple[int, dict, bytes]:
    return 200, JSON_TYPE, json.dumps(row).encode()


@pytest.mark.parametrize("door", [door for door in DOORS if door.handling == FORWARD and door.method != "WS"],
                         ids=lambda door: f"{door.method} {door.template}")
def test_every_passed_on_door_reaches_the_tabs_machine_as_it_was_asked(screen, peers, door):
    path = door.template.replace("{sid}", CHILD_TAB).replace("{run_id}", "wf_1").replace("{agent_id}", "a1")
    params = {"session_id": CHILD_TAB, "path": "~/x"} if door.is_named_by_query else None
    params = {"peer": "home"} if door.is_named_by_peer else params
    sent = {} if door.method == "GET" else {"data": {"tab": CHILD_TAB}} if door.body == "form" else {"json": {}}
    response = screen.request(door.method, path, params=params, **sent)
    assert response.status_code == 200
    assert [(request.method, request.path) for request in peers.home.doors()] == [(door.method, path)]


def test_a_fork_is_the_machines_tab_before_the_screen_has_the_answer(screen, peers):
    forked = peer_row(FORK_TAB, parent_id=TIER_TAB, title="A fork", tier="tiers/A")
    peers.home.replies[("POST", f"/sessions/{TIER_TAB}/fork")] = _answer(forked)
    answer = screen.post(f"/sessions/{TIER_TAB}/fork", json={"from_uuid": "u1"}).json()
    assert (answer["id"], answer["peer"], answer["agent_id"], answer["parent_id"]) == (
        FORK_TAB, "home", "agent_a", TIER_TAB)
    assert screen.post(f"/pty/{FORK_TAB}/send", json={"text": "go"}).status_code == 200
    assert peers.home.doors()[-1].path == f"/pty/{FORK_TAB}/send"
    assert _rows(screen)[FORK_TAB]["title"] == "A fork"


def test_a_changed_tab_is_answered_and_listed_as_this_screen_lists_it(screen, peers):
    renamed = peer_row(TIER_TAB, tier_tab="tiers/A", tier="tiers/A", title="renamed", list_in_other=False)
    peers.home.replies[("PATCH", f"/sessions/{TIER_TAB}")] = _answer(renamed)
    answer = screen.patch(f"/sessions/{TIER_TAB}", json={"title": "renamed"}).json()
    assert (answer["peer"], answer["agent_id"], answer["pin"]) == ("home", "agent_a", None)
    row = _rows(screen)[TIER_TAB]
    assert (row["title"], row["list_in_other"]) == ("renamed", False)


def test_a_closed_tab_leaves_the_list_at_once(screen, peers):
    assert CHILD_TAB in _rows(screen)
    assert screen.delete(f"/sessions/{CHILD_TAB}").status_code == 200
    assert CHILD_TAB not in _rows(screen)
    assert screen.delete(f"/sessions/{CHILD_TAB}").status_code == 404


def test_a_refusal_of_the_machine_changes_nothing_here(screen, peers):
    busy = (409, JSON_TYPE, b'{"detail": {"code": "account_busy"}}')
    peers.home.replies[("POST", f"/sessions/{TIER_TAB}/account")] = busy
    response = screen.post(f"/sessions/{TIER_TAB}/account", json={"account_id": "other"})
    assert (response.status_code, response.json()["detail"]["code"]) == (409, "account_busy")
    assert _rows(screen)[TIER_TAB]["account_id"] == "home_account"


def test_a_memo_is_saved_over_the_version_it_was_read_at(screen, peers):
    peers.home.replies[("GET", f"/sessions/{TIER_TAB}/note")] = (
        200, {**JSON_TYPE, "etag": "v1"}, b'{"content": "memo"}')
    assert screen.get(f"/sessions/{TIER_TAB}/note").headers["etag"] == "v1"
    screen.put(f"/sessions/{TIER_TAB}/note", json={"content": "new"}, headers={"If-Match": "v1"})
    screen.post(f"/sessions/{TIER_TAB}/seen", headers={"If-Match": "v1"})
    _, saved, seen = peers.home.doors()
    assert saved.headers["if-match"] == "v1" and json.loads(saved.body) == {"content": "new"}
    assert "if-match" not in seen.headers


def test_only_the_tabs_entry_of_the_settings_crosses(screen, peers):
    entry = {"child_forced": None, "unpin_to": "home_account", "pin_to": None}
    settings = {"accounts": [{"id": "home_account"}], "agents": [{"id": "agent_home"}], "tier_accounts": {
        "tiers": {"m": {"label": "a tier's name"}},
        "tab_accounts": {TIER_TAB: entry, CHILD_TAB: {"child_forced": "x"}}}}
    peers.home.replies[("GET", "/settings")] = _answer(settings)
    response = screen.get("/settings", params={"session_id": TIER_TAB})
    assert response.json() == {"tier_accounts": {"tab_accounts": {TIER_TAB: entry}}}
    peers.home.replies[("GET", "/settings")] = _answer({"tier_accounts": None})
    assert screen.get("/settings", params={"session_id": TIER_TAB}).json() == {"tier_accounts": {"tab_accounts": {}}}


def test_the_accounts_and_a_tasks_output_are_asked_of_the_tabs_machine(screen, peers):
    peers.home.replies[("GET", "/accounts")] = _answer([{"id": "home_account"}])
    assert screen.get("/accounts", params={"session_id": TIER_TAB}).json() == [{"id": "home_account"}]
    screen.get("/task-output", params={"session_id": TIER_TAB, "path": "/tmp/o"})
    assert peers.home.doors()[-1].query == f"path=%2Ftmp%2Fo&session_id={TIER_TAB}"


def test_closing_a_tier_goes_to_the_tabs_machine_with_the_form(screen, peers):
    form = {"tab": TIER_TAB, "evidence": "operator-door", "dry_run": "true"}
    response = screen.post("/tiers/close", params={"session_id": TIER_TAB}, data=form)
    assert response.status_code == 200
    (asked,) = peers.home.doors()
    assert asked.body == f"tab={TIER_TAB}&evidence=operator-door&dry_run=true".encode()


def test_a_list_sent_before_a_change_does_not_take_the_change_back(peers):
    learn()
    forked = peer_row(FORK_TAB, parent_id=TIER_TAB)
    watch = board._watches["home"]
    edits = watch.edits
    listed = board.adopt("home", forked)
    assert listed is not None and watch.edits != edits and board.owner_of(FORK_TAB) is not None
