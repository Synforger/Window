"""Voice for a tab of another machine: heard and read aloud by this machine with the settings of `as_agent`, with no
conversation and no call, and its sends marked `[aloud]` while a screen's speaker is on."""
import json

import pytest
from fastapi.testclient import TestClient

import backend.engine_wake.wake_patrol as patrol
from backend._common import state as common_state
from backend.main import app
from backend.routes import voice
from backend.tests.async_run import run
from backend.tests.peer_tabs.conftest import SCREEN, TIER_TAB, learn

VOICE = {"engine": "http://127.0.0.1:1", "speaker": 1, "marks": {"calm": {}},
         "listen": {"engine": "http://127.0.0.1:2", "turn": "/nowhere/turn.onnx"}}
#: The doors of a voice conversation and of a call, which stay shut for a tab of another machine.
CONVERSATION_DOORS = [
    ("POST", "voice/conversation"), ("DELETE", "voice/conversation"), ("POST", "voice/interruption"),
    ("GET", "voice/turn-model"), ("POST", "voice/call"), ("PATCH", "voice/call"), ("POST", "voice/call/volume"),
    ("PUT", "voice/call/speech"),
]
SPEECH_DOORS = ["voice/utterances", "voice/synthesis", "voice/reading"]


@pytest.fixture
def screen(peers):
    peers.config.settings["agents"]["agent_a"]["voice"] = dict(VOICE)
    peers.config.write()
    learn()
    peers.home.received.clear()
    return TestClient(app, client=SCREEN)


@pytest.fixture
def engine(monkeypatch):
    """The speech engine of `agent_a`, made up: the paths asked of it."""
    asked = []

    def answer(url, body, timeout):
        asked.append(url.removeprefix(VOICE["engine"]).split("?")[0])
        if "/audio_query" in url:
            return 200, "application/json", b'{"accent_phrases": [{"moras": [{"text": "A"}]}]}'
        return 200, "audio/wav", b"RIFF"

    monkeypatch.setattr(voice, "_call_engine", answer)
    return asked


@pytest.fixture
def speaker(monkeypatch):
    """Turn the speaker of one screen on for a tab."""
    monkeypatch.setattr(common_state, "speakers_by_conn", {})

    def turn_on(tab: str) -> None:
        common_state.speakers_by_conn["conn"] = {tab}

    return turn_on


def test_the_tab_is_read_aloud_with_the_voice_of_as_agent_and_holds_no_conversation(screen, peers):
    got = screen.get(f"/sessions/{TIER_TAB}/voice").json()
    assert (got["enabled"], got["speaks"], got["listen"], got["turn"]) == (True, True, True, False)
    assert got["marks"] == ["calm", "mute"]


def test_the_replies_are_synthesized_by_this_machine(screen, peers, engine):
    said = screen.post(f"/sessions/{TIER_TAB}/voice/utterances", json={"text": "[calm] こんにちは。"}).json()
    assert [(one["mark"], one["text"]) for one in said["utterances"]] == [("calm", "こんにちは。")]
    sound = screen.post(f"/sessions/{TIER_TAB}/voice/synthesis", json={"text": "こんにちは。"})
    assert (sound.status_code, sound.content) == (200, b"RIFF")
    assert screen.post(f"/sessions/{TIER_TAB}/voice/reading", json={"text": "a"}).json() == {"reading": "A"}
    assert engine == ["/audio_query", "/synthesis", "/audio_query"]
    assert peers.home.doors() == []


@pytest.mark.parametrize("door", SPEECH_DOORS)
def test_a_program_on_this_machine_is_refused_at_the_speech_doors(screen, peers, engine, door):
    refused = TestClient(app).post(f"/sessions/{TIER_TAB}/{door}", json={"text": "a"})
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "peer_tab_screen_only")
    assert engine == []


@pytest.mark.parametrize("method, door", CONVERSATION_DOORS)
def test_no_conversation_and_no_call_is_opened_for_the_tab(screen, peers, method, door):
    refused = screen.request(method, f"/sessions/{TIER_TAB}/{door}", json={"client": "c1"})
    assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "peer_tab_not_here")
    assert peers.home.doors() == []


def test_the_engine_of_as_agent_is_told_and_kept_awake_while_the_tab_is_read_aloud(screen, peers, speaker,
                                                                                  monkeypatch):
    service = {"label": "x.voice", "idle_minutes": 10}
    peers.config.settings["agents"]["agent_a"]["voice"]["engine_service"] = service
    peers.config.write()
    started = []
    monkeypatch.setattr(patrol.config, "AGENTS", peers.config.settings["agents"])
    monkeypatch.setattr(patrol, "speakers_by_conn", common_state.speakers_by_conn)
    monkeypatch.setattr(patrol, "_engines", {})
    monkeypatch.setattr(patrol, "_tasks", set())
    monkeypatch.setattr(patrol.engine_service, "answers", lambda url: False)
    monkeypatch.setattr(patrol.engine_service, "start", lambda label: started.append(label) or "made to fail")
    assert screen.get(f"/sessions/{TIER_TAB}/voice/engine").json() == {"engine": "asleep"}
    speaker(TIER_TAB)

    async def look_once() -> None:
        await patrol.look()
        while patrol._tasks:
            await patrol._tasks.copy().pop()

    run(look_once())
    assert started == ["x.voice"]


def test_an_agent_without_a_speech_engine_leaves_the_tab_listening_only(screen, peers):
    peers.config.settings["agents"]["agent_a"]["voice"] = {"listen": VOICE["listen"]}
    peers.config.write()
    got = screen.get(f"/sessions/{TIER_TAB}/voice").json()
    assert (got["enabled"], got["speaks"], got["listen"], got["turn"], got["marks"]) == (True, False, True, False, [])
    assert screen.get(f"/sessions/{TIER_TAB}/voice/engine").json() == {"engine": None}
    assert screen.post(f"/sessions/{TIER_TAB}/voice/synthesis", json={"text": "a"}).status_code == 409


def test_an_agent_that_speaks_and_does_not_listen_reads_the_tab_aloud(screen, peers):
    del peers.config.settings["agents"]["agent_a"]["voice"]["listen"]
    peers.config.write()
    got = screen.get(f"/sessions/{TIER_TAB}/voice").json()
    assert (got["enabled"], got["speaks"], got["listen"]) == (True, True, False)


def test_the_words_are_heard_by_this_machine(screen, peers, monkeypatch):
    monkeypatch.setattr(voice, "_call_listener", lambda url, *rest: (200, "application/json", b'{"text": "hi"}'))
    assert screen.post(f"/sessions/{TIER_TAB}/voice/input", json={"client": "c1"}).status_code == 200
    response = screen.post(f"/sessions/{TIER_TAB}/voice/transcription", content=b"sound",
                           headers={"Content-Type": "audio/webm"})
    assert response.json() == {"text": "hi"}
    assert screen.request("DELETE", f"/sessions/{TIER_TAB}/voice/input", json={"client": "c1"}).json() == {
        "closed": True}
    assert peers.home.doors() == []


# --- the `[aloud]` mark of a send ------------------------------------------------------------------------------------

def _sent_text(screen, peers, **body) -> str:
    assert screen.post(f"/pty/{TIER_TAB}/send", json=body).status_code == 200
    return json.loads(peers.home.doors()[-1].body)["text"]


@pytest.mark.parametrize("text, crossed", [
    ("聞こえる？", "[aloud] 聞こえる？"),
    ("[voice] 聞こえる？", "[voice] [aloud] 聞こえる？"),
    ("[aloud] もう付いている", "[aloud] もう付いている"),
    ("/compact", "/compact"),
    ("! ls", "! ls"),
    ("# 覚えておいて", "# 覚えておいて"),
])
def test_a_message_crosses_marked_while_the_speaker_here_is_on(screen, peers, speaker, text, crossed):
    speaker(TIER_TAB)
    assert _sent_text(screen, peers, text=text, enter=True) == crossed


@pytest.mark.parametrize("body", [{"text": "1", "enter": True, "answers_choice": True}, {"text": "下書き"}])
def test_what_is_no_message_crosses_unmarked(screen, peers, speaker, body):
    speaker(TIER_TAB)
    assert _sent_text(screen, peers, **body) == body["text"]


def test_a_message_crosses_unmarked_while_the_speaker_here_is_off(screen, peers, speaker):
    speaker("ses_eeeeeeeeeeee")
    assert _sent_text(screen, peers, text="聞こえる？", enter=True) == "聞こえる？"


@pytest.mark.parametrize("text, has_file, crossed", [
    ("これ見て", True, "[aloud] これ見て"),
    ("これ見て", False, "[aloud] これ見て"),
    ("", True, "[aloud]"),          # the other machine puts the files' line after it
    (None, True, "[aloud]"),
    ("/compact", True, "/compact"),
    ("", False, ""),
])
def test_a_message_with_files_crosses_marked_and_its_files_byte_for_byte(screen, peers, speaker, text, has_file,
                                                                        crossed):
    speaker(TIER_TAB)
    photo = b"\x89PNG\r\n\x00\xff"
    fields = {} if text is None else {"text": text}
    files = [("files", ("photo.png", photo, "image/png"))] if has_file else [("files", ("", b"", "text/plain"))]
    assert screen.post(f"/pty/{TIER_TAB}/send-with-files", data=fields, files=files).status_code == 200
    body = peers.home.doors()[-1].body
    head = b'name="text"\r\n\r\n'
    assert (body.split(head)[1].split(b"\r\n--")[0].decode() if head in body else "") == crossed
    assert not has_file or photo in body
