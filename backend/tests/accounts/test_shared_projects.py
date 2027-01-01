"""Moving a tab between two accounts that keep their records in one folder: the conversation is always written as a new
session next to its source, which names no login, and nothing is recorded to delete (`accounts/account_move.py`)."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi import HTTPException

import backend.accounts.tab_restart as tab_restart
import backend.terminal.runner as pty_runner
from backend._common.state import SleepMark
from backend.accounts.account_move import move_tab_account
from backend.fork.lineage import LineageCut
from backend.tests.accounts.conftest import CLAUDE_ID, uuids_of, write_record
from backend.tests.async_run import run as _run
from backend.tests.fork.test_fork import SAMPLE
from backend.tests.limit_samples import lines_of, message_row, stopped_mid_turn, tool_call, use_accounts


def _records(shared) -> list[str]:
    return sorted(path.name for path in shared.folder.glob("*.jsonl"))


OWNER = json.dumps({"type": "session-owner", "accountUuid": "login-of-personal", "sessionId": CLAUDE_ID})


def _new_record_of(shared) -> Path:
    """The record of the new session the tab was moved to, next to the one it came from."""
    new_id = shared.tab.resume_session_id
    assert new_id and new_id != CLAUDE_ID
    assert _records(shared) == sorted([f"{CLAUDE_ID}.jsonl", f"{new_id}.jsonl"])
    return shared.folder / f"{new_id}.jsonl"


@pytest.mark.parametrize("asleep", [False, True])
def test_a_move_opens_a_session_that_names_no_login(shared, asleep):
    """Claude Code stops at a window when a login opens a session that another login started."""
    write_record(shared.record, [OWNER, *SAMPLE, OWNER])
    tab = shared.tab
    if asleep:
        tab.sleep = SleepMark(claude_sid=CLAUDE_ID, record=str(shared.record), slept_at=int(time.time()),
                              account_id="personal")
    _run(move_tab_account(tab.id, "work", fallback_from="personal"))
    written = _new_record_of(shared)
    assert "session-owner" not in written.read_text(encoding="utf-8")
    assert uuids_of(written) == ["u1", "a1", "u2", "a2"]
    assert (tab.account_id, tab.fallback_from, tab.fallback_copy, tab.sleep) == ("work", "personal", None, None)
    assert shared.events == [f"kill {tab.id}", f"spawn {tab.id}"]
    assert shared.ended == [(tab.id, str(shared.record))]


@pytest.mark.parametrize("known_by", ["the sleep mark", "the conversation it was to reopen"])
def test_a_tab_bound_to_no_record_is_moved_from_the_one_it_names(shared, monkeypatch, known_by):
    """A claude that stopped at a window never announced itself, so the tab is bound to no record."""
    monkeypatch.setattr(pty_runner, "jsonl_path_for_session", lambda _sid: None)
    tab = shared.tab
    if known_by == "the sleep mark":
        tab.sleep = SleepMark(claude_sid=CLAUDE_ID, record=str(shared.record), slept_at=1, account_id="personal")
    else:
        tab.resume_session_id = CLAUDE_ID
    _run(move_tab_account(tab.id, "work"))
    assert uuids_of(_new_record_of(shared)) == ["u1", "a1", "u2", "a2"]


def test_a_sleeping_tab_whose_account_changed_still_reopens_the_conversation_of_the_shared_folder(shared):
    tab = shared.tab
    tab.sleep = SleepMark(claude_sid=CLAUDE_ID, record=str(shared.record), slept_at=1, account_id="personal")
    tab.account_id = "work"
    assert tab.sleeping_claude_sid() == CLAUDE_ID


def test_a_tab_a_usage_limit_stopped_is_written_with_the_tool_results_of_its_turn(shared):
    write_record(shared.record, lines_of(stopped_mid_turn()))
    _run(move_tab_account(shared.tab.id, "work", cut=LineageCut.THROUGH_TOOL_RESULTS, fallback_from="personal"))
    assert uuids_of(_new_record_of(shared)) == ["u1", "a1", "u2"]        # u2 is the tool's result; the limit's row is left


@pytest.mark.parametrize("why", ["a call with no answer", "a line not finished", "a turn still going"])
def test_a_conversation_cut_off_in_the_middle_is_written_up_to_its_cut(shared, why):
    if why == "a call with no answer":
        write_record(shared.record, lines_of([message_row("u1", None, "user", "hi"),
                                              message_row("a1", "u1", "assistant", "hello"),
                                              message_row("u2", "a1", "user", "read it"), tool_call("a2", "u2")]))
    elif why == "a line not finished":
        write_record(shared.record, [*SAMPLE, '{"type": "user", "uu'], whole_line_end=False)
    else:
        write_record(shared.record, [*SAMPLE, *lines_of([message_row("u3", "a2", "user", "go on"),
                                                         tool_call("a3", "u3")])])
    tab = shared.tab
    _run(move_tab_account(tab.id, "work", fallback_from="personal"))
    new_id = tab.resume_session_id
    assert new_id and new_id != CLAUDE_ID
    assert _records(shared) == sorted([f"{CLAUDE_ID}.jsonl", f"{new_id}.jsonl"])
    assert tab.fallback_copy is None                # nothing was written for another account: nothing to delete
    assert shared.record.is_file()                  # the record the tab came from stays


def test_a_move_by_hand_of_a_running_tab_writes_a_new_session_in_the_same_folder(shared):
    """The operator's move has not found the tab at a break, so the conversation is cut as before."""
    tab = shared.tab
    _run(move_tab_account(tab.id, "work", pin=True))
    assert tab.resume_session_id != CLAUDE_ID
    assert uuids_of(shared.folder / f"{tab.resume_session_id}.jsonl") == ["u1", "a1", "u2", "a2"]
    assert (tab.account_pinned, tab.fallback_copy) == (True, None)
    assert shared.record.is_file()


def test_a_record_written_before_the_accounts_shared_is_taken_off_the_tab_and_kept(shared):
    tab = shared.tab
    tab.account_id = "work"
    tab.fallback_from = "personal"
    tab.fallback_copy = str(shared.work_projects / shared.folder.name / f"{CLAUDE_ID}.jsonl")
    _run(move_tab_account(tab.id, "personal"))
    assert tab.fallback_copy is None
    assert shared.record.is_file()                  # it is the tab's own conversation: never deleted


@pytest.mark.parametrize("raises", [False, True])
def test_a_tab_whose_claude_could_not_be_stopped_is_not_moved(shared, monkeypatch, raises):
    async def not_stopped(_sid):
        if raises:
            raise OSError("no tmux")
        return False
    monkeypatch.setattr(tab_restart, "stop_tab", not_stopped)
    tab = shared.tab
    with pytest.raises(HTTPException) as refused:
        _run(move_tab_account(tab.id, "work", fallback_from="personal", pin=True))
    assert (refused.value.status_code, refused.value.detail["code"]) == (409, "tab_not_stopped")
    assert (tab.account_id, tab.account_pinned, tab.fallback_from, tab.resume_session_id) == (
        "personal", False, None, None)
    assert _records(shared) == [f"{CLAUDE_ID}.jsonl"]           # a session written for the move goes again
    assert shared.ended == [] and shared.events == []


def test_a_failure_to_write_the_new_session_pins_nothing(shared, monkeypatch):
    """The tab's record has no cut to carry the conversation from: the move is refused before the tab is pinned."""
    write_record(shared.record, lines_of([tool_call("a1", None)]))
    with pytest.raises(HTTPException):
        _run(move_tab_account(shared.tab.id, "work", pin=True))
    assert (shared.tab.account_id, shared.tab.account_pinned) == ("personal", False)
    assert shared.events == []


def test_a_new_session_for_the_other_account_goes_next_to_its_source_and_is_not_marked_as_moved(shared):
    from backend.fork.lineage import write_lineage  # noqa: PLC0415
    written = write_lineage(shared.tab.id, None, "work")
    assert (written.moved, written.path.parent) == (False, shared.folder)
    assert uuids_of(written.path) == ["u1", "a1", "u2", "a2"]


@pytest.mark.parametrize("spelling", ["personal", "work"])
def test_a_record_in_a_folder_two_accounts_share_is_never_deleted(shared, spelling):
    from backend.accounts.account_move import remove_written_copy  # noqa: PLC0415
    root = shared.projects if spelling == "personal" else shared.work_projects
    assert remove_written_copy(str(root / shared.folder.name / f"{CLAUDE_ID}.jsonl")) is False
    assert shared.record.is_file()


def test_a_record_in_a_folder_of_one_account_is_still_deleted(shared, monkeypatch):
    from backend.accounts.account_move import remove_written_copy  # noqa: PLC0415
    use_accounts(monkeypatch, {"personal": {"display_name": "Personal", "env": {}}})
    assert remove_written_copy(str(shared.record)) is True
    assert not shared.record.exists()


@pytest.mark.parametrize("known_by", ["its claude", "the sleep mark", "the conversation it was to reopen"])
def test_a_tab_whose_folder_was_renamed_is_moved_to_the_folder_of_the_new_name(shared, monkeypatch, known_by):
    """Its record is under the old name; claude looks for the new session under the name the folder has now."""
    old = shared.projects / "-work-old" / shared.record.name
    old.parent.mkdir()
    shared.record.rename(old)
    monkeypatch.setattr(pty_runner, "jsonl_path_for_session", lambda _sid: old if known_by == "its claude" else None)
    tab = shared.tab
    if known_by == "the sleep mark":
        tab.sleep = SleepMark(claude_sid=CLAUDE_ID, record=str(old), slept_at=1, account_id="personal")
    elif known_by == "the conversation it was to reopen":
        tab.resume_session_id = CLAUDE_ID
    _run(move_tab_account(tab.id, "work"))
    assert tab.resume_session_id not in (None, CLAUDE_ID)
    assert uuids_of(shared.folder / f"{tab.resume_session_id}.jsonl") == ["u1", "a1", "u2", "a2"]
    assert [path.name for path in old.parent.iterdir()] == [old.name]


def test_a_fork_of_a_tab_whose_folder_was_renamed_is_written_under_the_new_name(shared, monkeypatch):
    from backend.fork.lineage import write_lineage  # noqa: PLC0415
    old = shared.projects / "-work-old" / shared.record.name
    old.parent.mkdir()
    shared.record.rename(old)
    monkeypatch.setattr(pty_runner, "jsonl_path_for_session", lambda _sid: old)
    assert write_lineage(shared.tab.id, None, None).path.parent == shared.folder
