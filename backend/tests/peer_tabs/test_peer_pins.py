"""A tab of another machine pinned on this screen's list: kept on this machine, never sent, and kept while the tab may
still be open on its machine."""
import pytest
from fastapi.testclient import TestClient

from backend._common import list_pins
from backend._common.list_pin_moves import MOVE_DOWN, PIN, UNPIN
from backend.main import app
from backend.peer_tabs import board, row_store
from backend.tests.async_run import run
from backend.tests.peer_tabs.conftest import CHILD_TAB, NORMAL_TAB, SCREEN, TIER_TAB, learn, peer_rows, until

FOLDER = "agent_a"
HERE = "ses_dddddddddddd"


@pytest.fixture
def screen(peers, tmp_path, monkeypatch):
    """The screen, with the other machine's tabs read and one tab of this machine."""
    monkeypatch.setattr(list_pins, "LIST_PINS_PATH", tmp_path / "list_pins.json")
    monkeypatch.setattr(list_pins, "_pins", {})
    state = peers.state
    state.sessions_meta[HERE] = state.SessionDef(id=HERE, agent_id=FOLDER, title="here", created_at=0)
    learn()
    peers.home.received.clear()
    return TestClient(app, client=SCREEN)


def _pin(client: TestClient, tab: str, action: str = PIN):
    return client.post(f"/sessions/{tab}/pin", json={"action": action, "folder": FOLDER})


def _listed_pins(screen: TestClient) -> dict[str, int]:
    rows = screen.get("/sessions", params={"peers": 1}).json()
    return {row["id"]: row["pin"] for row in rows if row["pin"] is not None}


def _restart() -> None:
    board.close()
    board.__init__()


def _read_until_dropped(tab: str) -> None:
    """One screen connects until a list without `tab` among the chosen rows has been taken in."""
    async def look() -> None:
        board.screen_opened()
        await until(lambda: tab not in {row["id"] for row in row_store.load()["home"].rows})
        board.screen_closed()
    run(look())


def test_a_peer_tab_is_pinned_in_this_list_and_nothing_is_sent(screen, peers):
    assert _pin(screen, NORMAL_TAB).json() == {"ok": True, "pin": 0, "pin_folder": FOLDER}
    assert _listed_pins(screen) == {NORMAL_TAB: 0}
    assert board.overview_rows()[NORMAL_TAB]["pin_folder"] == FOLDER
    assert peers.home.doors() == []


def test_the_tabs_of_both_machines_are_ordered_in_one_folder(screen):
    _pin(screen, NORMAL_TAB)
    _pin(screen, HERE)
    assert _listed_pins(screen) == {HERE: 0, NORMAL_TAB: 1}
    assert _pin(screen, HERE, MOVE_DOWN).status_code == 200
    assert _listed_pins(screen) == {NORMAL_TAB: 0, HERE: 1}
    assert _pin(screen, NORMAL_TAB, UNPIN).status_code == 200
    assert _listed_pins(screen) == {HERE: 0}


def test_a_child_or_fork_of_another_machine_is_not_pinned(screen):
    response = _pin(screen, CHILD_TAB)
    assert (response.status_code, response.json()["detail"]["code"]) == (400, "pin_needs_top_tab")
    assert _listed_pins(screen) == {}


@pytest.mark.parametrize("body,code", [
    ({"action": "sideways", "folder": FOLDER}, "invalid_pin_action"),
    ({"action": "pin", "folder": 3}, "invalid_pin_folder")])
def test_a_pin_that_is_not_one_is_refused(screen, body, code):
    response = screen.post(f"/sessions/{NORMAL_TAB}/pin", json=body)
    assert (response.status_code, response.json()["detail"]["code"]) == (400, code)


def test_a_move_of_a_peer_tab_that_is_not_pinned_is_refused(screen):
    response = _pin(screen, NORMAL_TAB, MOVE_DOWN)
    assert (response.status_code, response.json()["detail"]["code"]) == (409, "not_pinned")


def test_a_program_of_this_machine_pins_no_tab_of_another(screen, peers):
    response = _pin(TestClient(app), NORMAL_TAB)
    assert (response.status_code, response.json()["detail"]["code"]) == (403, "peer_tab_screen_only")
    assert list_pins.fields_of(NORMAL_TAB)["pin"] is None


def test_the_pin_stays_after_a_restart_while_the_machine_has_not_answered(screen, peers):
    _pin(screen, NORMAL_TAB)
    peers.home.close()
    _restart()
    assert _pin(screen, HERE).status_code == 200
    assert _listed_pins(screen) == {HERE: 0, NORMAL_TAB: 1}


def test_the_pin_goes_once_the_machines_list_is_read_without_the_tab(screen, peers):
    _pin(screen, NORMAL_TAB)
    peers.home.sessions = [row for row in peer_rows() if row["id"] != NORMAL_TAB]
    _read_until_dropped(NORMAL_TAB)
    _pin(screen, HERE)
    assert list_pins.fields_of(NORMAL_TAB) == {"pin": None, "pin_folder": None}


def test_a_tab_that_is_open_but_no_longer_listed_keeps_its_pin(screen, peers):
    _pin(screen, NORMAL_TAB)
    peers.config.settings["agent_message_peers"]["home"]["show_tabs"]["tiers"] = ["tiers/A"]
    peers.config.write()
    _read_until_dropped(NORMAL_TAB)
    _pin(screen, HERE)
    assert list_pins.fields_of(NORMAL_TAB)["pin"] == 1


def test_closing_a_pinned_tab_from_this_screen_lets_its_pin_go(screen, peers):
    _pin(screen, NORMAL_TAB)
    assert screen.delete(f"/sessions/{NORMAL_TAB}").status_code == 200
    _pin(screen, HERE)
    assert list_pins.fields_of(NORMAL_TAB)["pin"] is None
    assert board.pinned_tabs() == set()


def test_an_unpinned_tab_is_no_longer_kept_as_pinned(screen):
    assert _pin(screen, NORMAL_TAB).status_code == 200
    assert board.pinned_tabs() == {NORMAL_TAB}
    _pin(screen, NORMAL_TAB, UNPIN)
    assert board.pinned_tabs() == set()
