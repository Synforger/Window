"""After a restart of this backend: the tabs of the other machine are listed and sent to from what was kept."""
from fastapi.testclient import TestClient

from backend.main import app
from backend.peer_tabs import board, row_store
from backend.tests.peer_tabs.conftest import CHILD_TAB, NORMAL_TAB, SCREEN, TIER_TAB, learn


def _restart() -> None:
    board.close()
    board.__init__()


def _listed(screen: TestClient) -> list[str]:
    return [row["id"] for row in screen.get("/sessions", params={"peers": 1}).json() if row.get("peer")]


def test_the_rows_read_once_are_listed_and_sent_to_while_the_machine_does_not_answer(peers):
    learn()
    peers.home.silent.add(f"/pty/{TIER_TAB}/send")
    peers.home.sessions = []
    reads = peers.home.list_reads
    _restart()
    screen = TestClient(app, client=SCREEN)
    assert _listed(screen) == [NORMAL_TAB, TIER_TAB, CHILD_TAB]
    assert set(board.overview_rows()) == {NORMAL_TAB, TIER_TAB, CHILD_TAB}
    assert screen.post(f"/pty/{TIER_TAB}/send", json={"text": "a"}).json()["detail"]["code"] == "peer_tab_unconfirmed"
    assert [request.path for request in peers.home.doors()] == [f"/pty/{TIER_TAB}/send"]
    assert peers.home.list_reads == reads
    assert row_store.PEER_TABS_PATH.stat().st_mode & 0o777 == 0o600


def test_a_tier_or_a_machine_taken_out_of_the_setting_lists_nothing_of_the_kept_rows(peers):
    learn()
    peers.config.settings["agent_message_peers"]["home"]["show_tabs"]["tiers"] = ["normal"]
    peers.config.write()
    _restart()
    screen = TestClient(app, client=SCREEN)
    assert _listed(screen) == [NORMAL_TAB]
    assert screen.post(f"/sessions/{TIER_TAB}/seen").status_code == 404
    del peers.config.settings["agent_message_peers"]["home"]["show_tabs"]
    peers.config.write()
    assert _listed(screen) == []
    assert screen.post(f"/sessions/{NORMAL_TAB}/seen").status_code == 404
    assert peers.home.doors() == []


def test_a_file_that_cannot_be_read_lists_nothing(peers):
    row_store.PEER_TABS_PATH.write_text("{not json")
    _restart()
    assert board.list_rows() == []
