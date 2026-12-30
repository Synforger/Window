"""Voice for a tab of another machine: heard by this machine with the settings of `as_agent`, never spoken."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.routes import voice
from backend.tests.peer_tabs.conftest import SCREEN, TIER_TAB, learn

VOICE = {"engine": "http://127.0.0.1:1", "speaker": 1, "marks": {"calm": {}},
         "listen": {"engine": "http://127.0.0.1:2", "turn": "/nowhere/turn.onnx"}}


@pytest.fixture
def screen(peers):
    peers.config.settings["agents"]["agent_a"]["voice"] = VOICE
    peers.config.write()
    learn()
    return TestClient(app, client=SCREEN)


def test_the_tab_listens_and_does_not_speak(screen, peers):
    got = screen.get(f"/sessions/{TIER_TAB}/voice").json()
    assert (got["enabled"], got["speaks"], got["listen"], got["turn"], got["marks"]) == (True, False, True, False, [])
    assert screen.get(f"/sessions/{TIER_TAB}/voice/engine").json() == {"engine": None}
    assert screen.post(f"/sessions/{TIER_TAB}/voice/input", json={"client": "c1"}).status_code == 200
    assert screen.request("DELETE", f"/sessions/{TIER_TAB}/voice/input", json={"client": "c1"}).json() == {
        "closed": True}
    assert screen.post(f"/sessions/{TIER_TAB}/voice/synthesis", json={"text": "a"}).status_code == 409
    assert peers.home.doors() == []


def test_the_words_are_heard_by_this_machine(screen, peers, monkeypatch):
    monkeypatch.setattr(voice, "_call_listener", lambda url, *rest: (200, "application/json", b'{"text": "hi"}'))
    response = screen.post(f"/sessions/{TIER_TAB}/voice/transcription", content=b"sound",
                           headers={"Content-Type": "audio/webm"})
    assert response.json() == {"text": "hi"}
    assert peers.home.doors() == []


def test_an_agent_that_does_not_listen_gives_the_tab_no_voice(screen, peers):
    del peers.config.settings["agents"]["agent_a"]["voice"]["listen"]
    peers.config.write()
    assert screen.get(f"/sessions/{TIER_TAB}/voice").json()["enabled"] is False
