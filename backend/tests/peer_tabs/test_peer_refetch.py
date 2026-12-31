"""Reading a conversation of another machine again from the screen: the history is the one the machine has now, it
crosses compressed, and the stream opened anew replays from the start of the machine's window."""
import gzip
import json

from fastapi.testclient import TestClient

from backend.main import app
from backend.tests.async_run import run
from backend.tests.peer_tabs.conftest import SCREEN, TIER_TAB, learn, until
from backend.tests.peer_tabs.test_peer_screen import Screen

HISTORY = f"/jsonl/history/{TIER_TAB}"


def _history(text: str) -> tuple[int, dict[str, str], bytes]:
    events = [{"type": "user_message", "sid": TIER_TAB, "uuid": str(number), "text": text * 50} for number in range(200)]
    body = json.dumps({"events": events, "positions": list(range(200)), "pos": 200, "reached": False, "oldest": 0})
    headers = {"content-type": "application/json", "content-encoding": "gzip"}
    return 200, headers, gzip.compress(body.encode())


def test_the_history_read_again_is_the_one_the_machine_has_now(peers):
    learn()
    peers.home.received.clear()
    screen = TestClient(app, client=SCREEN)
    for text in ("before", "after"):
        peers.home.replies[("GET", HISTORY)] = _history(text)
        answer = screen.get(HISTORY)
        assert answer.status_code == 200
        assert (len(answer.json()["events"]), answer.json()["events"][0]["text"]) == (200, text * 50)
    assert [asked.headers["accept-encoding"] for asked in peers.home.doors()] == ["gzip", "gzip"]


def test_a_stream_opened_anew_after_it_reads_the_conversation_from_no_offset(peers):
    learn()

    async def look() -> None:
        async with Screen(query=f"jsonl={TIER_TAB}:150"):
            await until(lambda: peers.home.jsonl_streams())
        async with Screen(query=f"jsonl={TIER_TAB}"):
            await until(lambda: len(peers.home.jsonl_streams()) == 2)
        assert [stream.offsets for stream in peers.home.jsonl_streams()] == [{TIER_TAB: 150}, {TIER_TAB: None}]

    run(look())
