"""A tab a move left without its claude is opened by the hold patrol's look (`owed_launches.py`), and who puts the mark on
and takes it off. The fixture is the one of `conftest.py`; `env.unstarted` holds the tabs with no claude."""
from __future__ import annotations

import logging
import time

import pytest
from fastapi import HTTPException

import backend.account_hold.hold_continue as hold_continue
import backend.account_hold.hold_patrol as patrol
import backend.account_hold.hold_resume as hold_resume
import backend.account_hold.new_conversation_account as new_conversation
import backend.routes.agent_messages as agent_messages
import backend.routes.hooks as hooks
from backend._common.lost_mark import LostMark
from backend._common.state import SleepMark, sessions_meta
from backend.account_hold.hold_envelope import continue_envelope
from backend.account_hold.hold_settings import read_rules
from backend.terminal.receipt import Stage
from backend.terminal.stop_result import StopResult
from backend.tests.account_hold.conftest import usage_row
from backend.tests.async_run import run, run_and_settle
from backend.tests.fork.test_fork import _setup_account_move, _setup_fork_env


@pytest.fixture
def owed(env, monkeypatch):
    """`env.leave(meta, debt=…)` is a tab a move left without a claude. `env.opened` collects the tabs that were opened,
    `env.sent` the messages; either starts the claude of the tab (which takes the mark off) while `env.claude_starts`."""
    import backend.account_hold.owed_launches as owed_launches  # noqa: PLC0415

    env.rows = [usage_row("personal"), usage_row("work")]
    env.opened, env.asked_to_move, env.claude_starts, env.running = [], [], True, set()

    def announce(session_id):
        if env.claude_starts:
            env.unstarted.discard(session_id)
            sessions_meta[session_id].launch_owed = False

    async def wake(session_id):
        env.opened.append(session_id)
        announce(session_id)
        return True

    async def send(session_id, text, **_kwargs):
        env.sent.append((session_id, text))
        announce(session_id)
        return Stage.DELIVERED

    async def move(session_id):
        env.asked_to_move.append(session_id)
        return True

    def leave(meta, *, debt: bool = False):
        env.unstarted.add(meta.id)
        meta.launch_owed, meta.owes_carry_on = True, debt

    monkeypatch.setattr(agent_messages, "wake_tab", wake)
    for module in (hold_continue, hold_resume):
        monkeypatch.setattr(module, "send_to_tab", send)
    # Only the look at the processes is replaced: that a tab asleep or starting is not without a claude stays the real rule.
    monkeypatch.setattr(new_conversation, "_runs_no_claude_and_no_command", lambda sid: sid in env.unstarted)
    monkeypatch.setattr(owed_launches, "move_before_reopen", move)
    monkeypatch.setattr(owed_launches, "claude_pid_in_pane", lambda sid: 4242 if sid in env.running else None)
    monkeypatch.setattr(owed_launches, "save_sessions_meta", lambda: None)
    monkeypatch.setattr(owed_launches, "_order", [])
    monkeypatch.setattr(owed_launches, "_failed", {})
    monkeypatch.setattr(owed_launches, "_looking", None)
    env.leave = leave
    return env


def _look(times: int = 1) -> None:
    for _ in range(times):
        run_and_settle(patrol.tick())


# --- the look ---

def test_a_tab_a_move_left_without_a_claude_is_opened_and_nothing_is_typed_to_it(owed):
    owed.leave(owed.other)
    _look(2)
    assert owed.opened == [owed.other.id] and owed.sent == [] and owed.other.launch_owed is False
    assert owed.asked_to_move == [owed.other.id]                # put on the account it may run on first


def test_a_tab_owed_a_message_to_carry_on_is_opened_by_it_and_is_sent_it_once(owed):
    owed.leave(owed.other, debt=True)
    _look(3)
    assert owed.sent == [(owed.other.id, continue_envelope("work", stopped=False))]
    assert owed.opened == [] and owed.other.owes_carry_on is False


def test_a_tab_still_to_be_told_it_was_cut_off_is_opened_and_nothing_is_typed_to_it(owed):
    owed.leave(owed.other, debt=True)
    owed.other.lost = LostMark(claude_sid="c1", stop="u1", stopped_at=1.0, found_at=2.0)
    _look(3)
    assert owed.opened == [owed.other.id] and owed.sent == [] and owed.other.launch_owed is False


def test_a_tab_the_operator_ended_after_its_claude_had_started_is_not_woken(owed):
    owed.leave(owed.tab, debt=True)
    owed.leave(owed.other)
    hooks._clear_owed_launch(owed.tab.id)                       # its claude announced itself, then `/exit`
    _look(2)
    assert owed.opened == [owed.other.id] and owed.sent == []


def _asleep(env, meta):
    meta.sleep = SleepMark(claude_sid="c1", record="/r.jsonl", slept_at=1)


def _asked_to_move(env, meta):
    meta.pause_asked_at = time.time()


def _something_runs(env, meta):
    env.unstarted.discard(meta.id)          # a launch under way or a command in the shell: it is not without a claude


@pytest.mark.parametrize("condition", [_asleep, _asked_to_move, _something_runs])
def test_a_marked_tab_is_left_while_something_else_has_it(owed, condition):
    owed.leave(owed.other)
    condition(owed, owed.other)
    _look()
    assert owed.opened == [] and owed.asked_to_move == []


def test_the_mark_comes_off_a_tab_whose_claude_runs_so_that_its_exit_is_not_taken_back(owed):
    owed.leave(owed.other)
    owed.unstarted.discard(owed.other.id)
    owed.running.add(owed.other.id)                             # a move whose stop failed: its claude is still there
    _look()
    assert owed.other.launch_owed is False and owed.opened == []
    owed.running.clear()
    owed.unstarted.add(owed.other.id)                           # then `/exit`
    _look()
    assert owed.opened == []


def test_one_tab_a_look_and_a_tab_that_does_not_start_goes_behind_and_is_given_up(owed, caplog):
    owed.claude_starts = False
    owed.leave(owed.tab)
    owed.leave(owed.other)
    with caplog.at_level(logging.WARNING, logger="backend.account_hold.owed_launches"):
        _look(8)
    assert owed.opened == [owed.tab.id, owed.other.id] * 3
    assert (owed.tab.launch_owed, owed.other.launch_owed) == (False, False)
    assert sum("owed launch: gave up" in record.getMessage() for record in caplog.records) == 2


def test_nothing_is_tried_while_no_account_is_clear_for_the_message(owed):
    import backend.account_hold.owed_launches as owed_launches  # noqa: PLC0415
    owed.leave(owed.tab, debt=True)
    owed.rows = [usage_row("personal", seven=95)]
    assert run(owed_launches.open_owed_launch(owed.rows, read_rules(), time.time())) is None
    assert owed.asked_to_move == [] and owed.sent == [] and owed.tab.launch_owed is True


# --- who marks ---

def test_a_move_marks_the_tab_until_its_claude_announces_itself(tmp_path, monkeypatch, isolated_state):
    sessions_mod, tab, _src, _work_dir, _events = _setup_account_move(tmp_path, monkeypatch, isolated_state)
    run(sessions_mod.move_session_account(tab.id, {"account_id": "work"}))
    assert tab.launch_owed is True
    hooks._clear_owed_launch(tab.id)
    assert tab.launch_owed is False


@pytest.mark.parametrize("answer, marked", [(StopResult.PANE_UNKNOWN, False), (StopResult.NOT_STOPPED, True)],
                         ids=["the pane could not be read", "the claude would not stop"])
def test_a_move_by_hand_whose_stop_failed_is_refused_in_the_same_words(tmp_path, monkeypatch, isolated_state, answer,
                                                                       marked):
    """Only a stop that may have ended the claude marks the tab to be opened again."""
    import backend.accounts.account_move as account_move  # noqa: PLC0415
    sessions_mod, tab, _src, _work_dir, _events = _setup_account_move(tmp_path, monkeypatch, isolated_state)
    before = tab.account_id

    async def stop(_sid):
        return answer
    monkeypatch.setattr(account_move, "stop_tab_claude", stop)
    with pytest.raises(HTTPException) as refused:
        run(sessions_mod.move_session_account(tab.id, {"account_id": "work"}))
    detail = refused.value.detail
    assert (refused.value.status_code, detail["code"]) == (409, "tab_not_stopped")
    assert detail["message"] == "このタブの Claude を止められなかったので、 口座は移していません"
    assert tab.launch_owed is marked and tab.account_id == before


def test_a_restart_owes_no_launch_of_a_move(tmp_path, monkeypatch, isolated_state):
    import backend.routes.sessions as sessions_mod  # noqa: PLC0415
    _chat, tab, _src = _setup_fork_env(tmp_path, monkeypatch, isolated_state)

    async def stopped(_sid):
        return True
    monkeypatch.setattr(sessions_mod, "stop_tab_claude", stopped)
    tab.launch_owed = True
    assert run(sessions_mod.restart_session(tab.id)) == {"ok": True}
    assert tab.launch_owed is False
