"""A text typed while Claude answers is queued, and its prompt row is not written until the turn's next break. The confirm
(`backend/terminal/confirm.py`) stops waiting at the row of the queueing and answers `confirmed: False`, which the caller
reads as "queued"; a quiet tab still waits for the prompt row that follows at once."""
from __future__ import annotations

import json
import time

import pytest

from backend.terminal import confirm as confirm_mod
from backend.tests.async_run import run

TEXT = "[voice] please look at the slow screen\nand say what you find"
WAIT = 0.6


def _queued(text: str) -> dict:
    return {"type": "queue-operation", "operation": "enqueue", "content": text}


def _prompt(text: str) -> dict:
    return {"type": "user", "message": {"role": "user", "content": text}}


@pytest.fixture
def confirm(tmp_path, monkeypatch):
    """Confirm TEXT against a record that holds `rows` after the typing: (the answer, the seconds it took)."""
    monkeypatch.setattr(confirm_mod, "CONFIRM_TIMEOUT_SEC", WAIT)

    def _confirm(rows: list[dict], *, text: str = TEXT, is_slash: bool = False, in_a_turn: bool = True):
        record = tmp_path / "record.jsonl"
        before = json.dumps(_queued(text)) + "\n"      # the same text queued earlier is before the typing
        record.write_text(before + "".join(json.dumps(row) + "\n" for row in rows))
        started = time.monotonic()
        result = run(confirm_mod._confirm_after_send("ses_x", text, record, len(before.encode()), is_slash,
                                                     in_a_turn=in_a_turn))
        return result, time.monotonic() - started
    return _confirm


def test_a_text_queued_in_a_turn_ends_the_wait_and_is_not_called_confirmed(confirm):
    result, took = confirm([_queued(TEXT)])
    assert result == {"ok": True, "confirmed": False}
    assert took < WAIT / 2


def test_a_text_queued_and_read_before_the_look_is_confirmed(confirm):
    result, _took = confirm([_queued(TEXT), _prompt(TEXT)])
    assert result == {"ok": True, "confirmed": True}


@pytest.mark.parametrize("rows", [
    pytest.param([], id="nothing written"),
    pytest.param([_queued("another tab's message")], id="another text queued"),
    pytest.param([{"type": "queue-operation", "operation": "remove", "content": TEXT}], id="taken out of the queue"),
])
def test_no_row_of_the_text_waits_to_the_end(confirm, rows):
    result, took = confirm(rows)
    assert result == {"ok": True, "confirmed": False}
    assert took >= WAIT


def test_a_quiet_tab_waits_for_the_prompt_row(confirm):
    result, took = confirm([_queued(TEXT)], in_a_turn=False)
    assert result == {"ok": True, "confirmed": False}
    assert took >= WAIT


def test_a_command_is_not_ended_by_a_queued_row(confirm, monkeypatch):
    monkeypatch.setattr(confirm_mod, "jsonl_path_for_session", lambda session_id: None)
    _result, took = confirm([_queued("/clear")], text="/clear", is_slash=True)
    assert took >= WAIT
