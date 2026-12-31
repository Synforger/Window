"""A new tab made on another machine from this screen: what is offered, what crosses, and the tab staying listed."""
import json

import pytest
from fastapi.testclient import TestClient

from backend._common import config as _config
from backend.main import app
from backend.peer_tabs import board, row_store
from backend.tests.async_run import run
from backend.tests.peer_tabs.conftest import NORMAL_TAB, SCREEN, TIER_TAB, learn, peer_row, peer_rows, until

JSON_TYPE = {"content-type": "application/json"}
NEW_TAB = "ses_eeeeeeeeeeee"
NEW_FORK = "ses_ffffffffffff"
AT_HOME = {"peer": "home"}


def _new_row(tab: str = NEW_TAB, **fields: object) -> dict:
    return peer_row(tab, title="new", tier="normal", created_at=9, **fields)


@pytest.fixture
def screen(peers):
    learn()
    peers.home.received.clear()
    peers.home.replies[("POST", "/sessions")] = (200, JSON_TYPE, json.dumps(_new_row()).encode())
    peers.home.replies[("GET", "/agents")] = (
        200, JSON_TYPE, b'[{"id": "other", "display_name": "Other"}, {"id": "agent_home", "display_name": "Home one"}]')
    return TestClient(app, client=SCREEN)


def _listed(screen: TestClient) -> list[str]:
    return [row["id"] for row in screen.get("/sessions", params={"peers": 1}).json() if row.get("peer")]


def _make(screen: TestClient):
    return screen.post("/sessions", params=AT_HOME, json={"agent_id": "agent_home"})


def _read_until(condition) -> None:
    async def look() -> None:
        board.screen_opened()
        await until(condition)
        board.screen_closed()
    run(look())


def test_each_machine_that_shows_tabs_offers_its_agent_by_the_name_it_has_there(screen, peers):
    assert screen.get("/peer-tabs/agents").json() == [{"peer": "home", "agent_id": "agent_home", "display_name": "Home one"}]


def test_a_machine_that_does_not_answer_is_still_offered_under_this_screens_agent(screen, peers):
    peers.home.close()
    assert screen.get("/peer-tabs/agents").json() == [{"peer": "home", "agent_id": "agent_home", "display_name": "Agent A"}]


def test_a_program_of_this_machine_is_offered_no_other_machine(screen, peers):
    assert TestClient(app).get("/peer-tabs/agents").json() == []
    assert peers.home.doors() == []


def test_the_list_can_name_this_machine_by_its_display_name_or_else_its_own(screen, monkeypatch):
    monkeypatch.setattr(_config, "MACHINE_NAME", "company", raising=False)
    monkeypatch.setattr(_config, "MACHINE_DISPLAY_NAME", "Company Mac", raising=False)
    assert screen.get("/peer-tabs/here").json() == {"machine": "company", "display_name": "Company Mac"}


def test_a_new_tab_is_made_on_that_machine_as_its_listed_agent(screen, peers):
    body = {"agent_id": "someone_else", "account_id": "home_account", "list_folder": "agent_a/x", "ide_window": "w"}
    made = screen.post("/sessions", params=AT_HOME, json=body)
    assert made.status_code == 200
    assert (made.json()["id"], made.json()["peer"], made.json()["agent_id"]) == (NEW_TAB, "home", "agent_a")
    (sent,) = peers.home.doors()
    assert (sent.method, sent.path, sent.query) == ("POST", "/sessions", "")
    assert json.loads(sent.body) == {"agent_id": "agent_home", "account_id": "home_account"}
    assert NEW_TAB in _listed(screen)
    assert peers.state.sessions_meta == {}


def test_the_accounts_offered_are_that_machines(screen, peers):
    peers.home.replies[("GET", "/accounts")] = (200, JSON_TYPE, b'[{"id": "h", "display_name": "H"}]')
    assert screen.get("/accounts", params=AT_HOME).json() == [{"id": "h", "display_name": "H"}]
    assert [(r.method, r.path, r.query) for r in peers.home.doors()] == [("GET", "/accounts", "")]


def test_the_tab_made_here_and_its_fork_stay_listed_after_a_restart_and_a_new_list(screen, peers):
    _make(screen)
    peers.home.sessions = peer_rows() + [_new_row(), _new_row(NEW_FORK, parent_id=NEW_TAB)]
    board.close()
    board.__init__()
    assert NEW_TAB in _listed(screen)
    _read_until(lambda: NEW_FORK in {row["id"] for row in board.list_rows()})
    assert {NEW_TAB, NEW_FORK, NORMAL_TAB, TIER_TAB} <= set(_listed(screen))


def test_closing_it_from_this_screen_forgets_it(screen, peers):
    _make(screen)
    assert screen.delete(f"/sessions/{NEW_TAB}").status_code == 200
    assert NEW_TAB not in _listed(screen)
    assert row_store.load()["home"].made == frozenset()


def test_a_tab_closed_on_its_machine_is_forgotten_at_the_next_list(screen, peers):
    _make(screen)
    _read_until(lambda: not row_store.load()["home"].made)
    assert NEW_TAB not in _listed(screen)


def test_a_machine_that_is_gone_makes_no_tab_anywhere(screen, peers):
    peers.home.close()
    response = _make(screen)
    assert (response.status_code, response.json()["detail"]["code"]) == (503, "peer_tab_unreachable")
    assert peers.state.sessions_meta == {}


@pytest.mark.parametrize("name", ["elsewhere", ""])
def test_a_machine_that_shows_no_tabs_makes_no_tab_anywhere(screen, peers, name):
    response = screen.post("/sessions", params={"peer": name}, json={"agent_id": "agent_a"})
    assert (response.status_code, response.json()["detail"]["code"]) == (409, "peer_tab_not_here")
    assert peers.state.sessions_meta == {} and peers.home.doors() == []


@pytest.mark.parametrize("method,path", [("POST", "/sessions"), ("GET", "/accounts")])
def test_a_program_of_this_machine_makes_no_tab_and_reads_no_account_there(screen, peers, method, path):
    response = TestClient(app).request(method, path, params=AT_HOME, json={"agent_id": "agent_home"})
    assert (response.status_code, response.json()["detail"]["code"]) == (403, "peer_tab_screen_only")
    assert peers.home.doors() == [] and peers.state.sessions_meta == {}
