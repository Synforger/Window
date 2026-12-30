"""The other machine of these tests says nothing on the standard error when a caller hangs up before its answer: it answers in threads that outlive the test
that asked, and what they print would land in the captured output of whatever test runs then. Any other error of it is still printed."""
from __future__ import annotations

import socket
import struct
import threading
import time
from urllib.parse import urlsplit

import pytest

from backend.tests.peer_tabs.fake_peer import FakePeer


@pytest.fixture
def peer():
    made = FakePeer()
    yield made
    made.close()


def _wait_for_the_answers(seconds: float = 3.0) -> None:
    """Wait until no thread of a server is answering."""
    end = time.monotonic() + seconds
    while any("process_request_thread" in thread.name for thread in threading.enumerate()):
        assert time.monotonic() < end, "an answer never ended"
        time.sleep(0.01)


def _ask_and_hang_up(peer: FakePeer) -> None:
    with socket.create_connection((urlsplit(peer.url).hostname, urlsplit(peer.url).port)) as caller:
        # with no lingering, closing resets the connection, so that the first write of the answer fails
        caller.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        caller.sendall(b"GET /sessions HTTP/1.1\r\nhost: x\r\n\r\n")
        time.sleep(0.02)


def test_a_caller_that_hangs_up_before_the_answer_leaves_nothing_on_the_standard_error(peer, capsys):
    peer.delay_sec = 0.1
    _ask_and_hang_up(peer)
    _wait_for_the_answers()
    assert peer.list_reads == 1 and capsys.readouterr().err == ""


def test_another_error_of_the_other_machine_is_still_printed(peer, capsys):
    peer.sessions = [{"not json": object()}]
    _ask_and_hang_up(peer)
    _wait_for_the_answers()
    assert "TypeError" in capsys.readouterr().err
