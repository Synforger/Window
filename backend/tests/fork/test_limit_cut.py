"""The cut that carries the tool results of a turn a usage limit stopped and leaves the limit's row out
(`fork/fork.py`, `fork/lineage.py`)."""
from __future__ import annotations

import json

from backend.fork.fork import is_limit_stop_row, latest_clean_fork_point, latest_cut_through_tool_results
from backend.fork.lineage import LineageCut, write_lineage
from backend.tests.fork.test_fork import _setup_account_move
from backend.tests.limit_samples import (limit_stop_row, lines_of, message_row, stopped_mid_turn, tool_call,
                                         tool_result)


def _uuids(lines: list[str]) -> list[str]:
    return [json.loads(line)["uuid"] for line in lines if line.strip()]


def test_only_a_usage_limit_row_is_a_limit_stop():
    assert is_limit_stop_row(limit_stop_row("x", None))
    assert not is_limit_stop_row(limit_stop_row("x", None, error="authentication_failed"))
    assert not is_limit_stop_row(limit_stop_row("x", None, apiErrorIsTransient=True))
    assert not is_limit_stop_row(message_row("x", None, "assistant", "hello"))


def test_the_stop_of_the_week_is_read_by_its_error_and_not_by_its_wording():
    row = limit_stop_row("x", None)
    row["message"]["content"][0]["text"] = "You've hit your weekly limit · resets Nov 28 at 6pm"
    assert is_limit_stop_row(row)


def test_the_cut_through_tool_results_keeps_the_result_and_drops_the_limit_row():
    lines = lines_of(stopped_mid_turn())
    assert latest_cut_through_tool_results(lines) == "u2"
    # the default cut counts the limit's own row as a finished answer, and would carry it
    assert latest_clean_fork_point(lines) == "lim1"


def test_a_conversation_ending_in_a_tool_call_falls_back_to_the_clean_point_without_the_limit_row():
    # the latest clean point is the prompt before the call: the call has no result to keep
    rows = [message_row("u1", None, "user", "go"), message_row("a1", "u1", "assistant", "text"),
            message_row("u2", "a1", "user", "more"), tool_call("a2", "u2"), limit_stop_row("lim1", "a2")]
    assert latest_cut_through_tool_results(lines_of(rows)) == "u2"


def _side_by_side(rows: list[dict]) -> list[dict]:
    """The same rows as calls of one message."""
    for row in rows:
        row["message"]["id"] = "msg-together"
    return rows


def _turn_with_two_calls_together() -> list[dict]:
    """A prompt and two calls of one message, each with a result that hangs from its own call, then the next call's result."""
    return [message_row("u1", None, "user", "go"), *_side_by_side([tool_call("a1", "u1"), tool_call("a2", "a1")]),
            tool_result("r1", "a1", "a1"), tool_result("r2", "a2", "a2"),
            tool_call("a3", "r2"), tool_result("r3", "a3", "a3")]


def test_a_call_still_waiting_costs_that_step_and_not_the_results_before_it():
    rows = [*_turn_with_two_calls_together(), tool_call("a4", "r3")]
    assert latest_cut_through_tool_results(lines_of(rows)) == "r3"
    assert latest_clean_fork_point(lines_of(rows)) == "u1"          # where the cut used to fall


def test_a_message_with_one_of_its_calls_still_waiting_is_left_out_whole():
    rows = [message_row("u1", None, "user", "go"), tool_call("a1", "u1"), tool_result("r1", "a1", "a1"),
            *_side_by_side([message_row("a2", "r1", "assistant", "both"), tool_call("a3", "a2"), tool_call("a4", "a3")]),
            tool_result("r3", "a3", "a3")]
    assert latest_cut_through_tool_results(lines_of(rows)) == "r1"


def test_a_call_given_up_long_ago_does_not_pull_the_cut_back():
    rows = [message_row("u1", None, "user", "go"), tool_call("a1", "u1"), message_row("u2", "a1", "user", "leave it"),
            tool_call("a2", "u2"), tool_result("r2", "a2", "a2")]
    assert latest_cut_through_tool_results(lines_of(rows)) == "r2"


def test_writing_a_conversation_carries_the_results_of_calls_made_side_by_side(tmp_path, monkeypatch, isolated_state):
    rows = [*_turn_with_two_calls_together(), tool_call("a4", "r3")]
    _sessions, tab, _src, _work, _events = _setup_account_move(tmp_path, monkeypatch, isolated_state, lines_of(rows))
    written = write_lineage(tab.id, None, "work", cut=LineageCut.THROUGH_TOOL_RESULTS)
    carried = [json.loads(line) for line in written.path.read_text().splitlines()]
    assert [row["uuid"] for row in carried] == ["u1", "a1", "a2", "r1", "r2", "a3", "r3"]
    assert {row["uuid"]: row["parentUuid"] for row in carried} == {
        row["uuid"]: row["parentUuid"] for row in rows if row["uuid"] != "a4"}


def test_writing_a_stopped_conversation_keeps_its_tool_results_and_leaves_the_limit_row_out(
        tmp_path, monkeypatch, isolated_state):
    """The sample is a record in the shape a real one has: the move carries the turn up to its last tool result."""
    sessions_mod, tab, src, work_dir, _events = _setup_account_move(
        tmp_path, monkeypatch, isolated_state, lines_of(stopped_mid_turn()))
    written = write_lineage(tab.id, None, "work", cut=LineageCut.THROUGH_TOOL_RESULTS)
    assert written.moved is True
    assert written.path.parent == work_dir
    carried = written.path.read_text().splitlines()
    assert _uuids(carried) == ["u1", "a1", "u2"]
    assert not any(json.loads(line).get("isApiErrorMessage") for line in carried)
    assert all(json.loads(line)["sessionId"] == written.claude_id for line in carried)
    assert _uuids(src.read_text().splitlines()) == ["u1", "a1", "u2", "lim1"]      # the source is untouched


def test_the_default_cut_is_unchanged(tmp_path, monkeypatch, isolated_state):
    rows = [message_row("u1", None, "user", "go"), message_row("a1", "u1", "assistant", "done"),
            message_row("u2", "a1", "user", "next"), tool_call("a2", "u2"), tool_result("u3", "a2", "a2")]
    _sessions, tab, _src, _work, _events = _setup_account_move(tmp_path, monkeypatch, isolated_state, lines_of(rows))
    written = write_lineage(tab.id, None, "work")
    assert _uuids(written.path.read_text().splitlines()) == ["u1", "a1", "u2"]
