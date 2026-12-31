"""The lost resume patrol (`lost_resume/lost_patrol.py`): a tab cut off in the middle of its work is found, started and
told once, and reported to its parent or the operator when it cannot be told. tmux, the typing, the account move and the
push are stood in for; the record and the tab list are real."""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

import backend.lost_resume.lost_patrol as patrol
import backend.lost_resume.lost_sensors as sensors
from backend._common import state as state_mod
from backend._common.new_conversation_mark import NewConversationMark
from backend._common.state import register_session
from backend.accounts.tab_claim import claimed
from backend.jsonl.jsonl_predicates import lost_stop_told
from backend.lost_resume import lost_judgement as judgement
from backend.terminal.pty_discover import ClaudeLook, PaneState
from backend.terminal.receipt import Stage
from backend.tests.async_run import run
from backend.tests.limit_samples import iso, message_row

ABSENT = PaneState(has_session=False, runs_claude=False)
RUNS = PaneState(has_session=True, runs_claude=True)
SILENT = PaneState(has_session=False, runs_claude=None)


def _cut_off(path, now: float, uuid: str = "r1") -> None:
    """A record that ends in the result of a tool call: the turn was never answered to its end."""
    call = message_row("a1", "u1", "assistant", [{"type": "tool_use", "id": "t", "name": "Read", "input": {}}],
                       iso(now - 70))
    result = message_row(uuid, "a1", "user", [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}],
                         iso(now - 60))
    path.write_text("".join(json.dumps(row) + "\n" for row in (message_row("u1", None, "user", "go", iso(now - 80)),
                                                                call, result)))


@pytest.fixture
def env(tmp_path, monkeypatch, isolated_state, agent_folder):
    """One tab with no claude whose conversation was cut off a minute ago."""
    now = time.time()
    tab = register_session("agent_a", title="Tab")
    env = SimpleNamespace(tab=tab, now=now, records={}, panes={}, sent=[], pushed=[], told=[], moves=[], at_break=True,
                          stage=Stage.DELIVERED, gated=set(), tmp=tmp_path, agent_folder=agent_folder)

    def _record(session_id: str):
        path = tmp_path / f"{session_id}.jsonl"
        _cut_off(path, now)
        env.records[session_id] = path
        env.panes[session_id] = ABSENT
    env.add = _record
    _record(tab.id)

    monkeypatch.setattr(sensors, "scan_panes", lambda ids: {sid: env.panes[sid] for sid in ids if sid in env.panes})
    monkeypatch.setattr(sensors.jsonl_watcher, "get_jsonl_for", lambda sid: env.records.get(sid))
    monkeypatch.setattr(sensors, "reopen_claude_sid", lambda sid: sid)
    monkeypatch.setattr(sensors, "shell_runs_command", lambda _sid: False)
    monkeypatch.setattr(sensors, "look_for_claude", lambda _sid: ClaudeLook(pid=4242))
    monkeypatch.setattr(sensors, "claude_started_at", lambda _pid: time.time())
    monkeypatch.setattr(sensors, "_at_break", lambda _sid, _facts: env.at_break)
    monkeypatch.setattr(sensors, "account_to_run_on", lambda meta, *_: None if meta.id in env.gated else "personal")
    monkeypatch.setattr(sensors, "account_of", lambda _meta: "personal")
    monkeypatch.setattr(patrol, "read_all_rate_limits_tail", lambda: [])
    monkeypatch.setattr(patrol, "read_hold_rules", lambda: {})
    monkeypatch.setattr(patrol, "machine_is_short_of_memory", lambda: False)
    monkeypatch.setattr(patrol, "_waking", {})
    monkeypatch.setattr(patrol, "_owed_absent", set())
    monkeypatch.setattr(sensors, "no_account_clear", lambda sid: sid in env.gated)
    env.started_anew = []

    async def _start_anew(session_id):
        with claimed(session_id) as free:           # it opens on the account chosen then: the tab must not be held
            env.started_anew.append((session_id, free))
        return True
    monkeypatch.setattr(patrol, "start_owed_conversation", _start_anew)

    async def _move(session_id, *, with_shell):
        with claimed(session_id) as free:           # the real move claims the tab: it must not be held here
            env.moves.append((session_id, free))
        return True
    monkeypatch.setattr(patrol, "move_before_reopening", _move)

    async def _send(session_id, text):
        env.sent.append((session_id, text))
        return env.stage
    monkeypatch.setattr(patrol, "send_to_tab", _send)

    async def _push(body, _title, session_id):
        env.pushed.append((session_id, body))
    monkeypatch.setattr(patrol, "broadcast_push", _push)

    async def _tell(meta, mark, reason):
        env.told.append((meta.id, reason))
        return True
    monkeypatch.setattr(patrol, "tell_parent", _tell)
    return env


def _look(*, first: bool = False) -> dict[str, str]:
    """One look, and the starts it began carried to their end."""
    async def _once():
        acted = await patrol.tick(first=first)
        await asyncio.gather(*patrol._waking.values())
        return acted
    return run(_once())


def _told_tabs(env) -> list[str]:
    return [session_id for session_id, _ in env.sent]


def _child(env) -> str:
    child = register_session("agent_a", title="Child", child=True, parent_id=env.tab.id)
    memo = env.agent_folder / "pages" / child.id / "memo.md"
    memo.parent.mkdir(parents=True)
    memo.write_text("- 状態: 作業中\n", encoding="utf-8")
    env.add(child.id)
    return child.id


def test_the_first_look_only_marks_and_the_next_one_starts_the_tab_and_tells_it(env):
    assert _look(first=True) == {env.tab.id: judgement.MARK}
    assert env.sent == [] and env.tab.lost.stop == "r1"
    _look()
    assert _told_tabs(env) == [env.tab.id] and lost_stop_told(env.sent[0][1]) == "r1"
    assert env.moves == [(env.tab.id, True)]                 # moved before the claim
    assert env.tab.lost.sent_count == 1
    _look()
    assert len(env.sent) == 1                                # not again while it may be on its way


def _append(env, row: dict) -> None:
    with env.records[env.tab.id].open("a") as fh:
        fh.write(json.dumps(row) + "\n")


def test_the_mark_and_the_debts_go_once_the_message_was_answered(env):
    env.tab.owes_carry_on, env.tab.pause_asked_at = True, 1.0
    _look(first=True)
    _look()
    _append(env, message_row("c8", "r1", "user", env.sent[0][1], iso(time.time())))
    _look()
    assert env.tab.lost is not None                          # it is in the record, and nothing was said yet
    _append(env, message_row("a9", "c8", "assistant", [{"type": "text", "text": "carrying on"}], iso(time.time())))
    assert _look() == {env.tab.id: judgement.DELIVERED}
    assert env.tab.lost is None and env.tab.owes_carry_on is False and env.tab.pause_asked_at is None


def test_nothing_is_typed_and_nothing_marked_while_tmux_does_not_answer(env):
    env.panes[env.tab.id] = SILENT
    assert _look(first=True) == {} and env.tab.lost is None
    env.panes[env.tab.id] = ABSENT
    _look()
    env.panes[env.tab.id] = SILENT
    _look()
    _look()
    assert env.sent == [] and env.tab.lost is not None


def test_a_tab_another_message_woke_is_told_at_its_next_break(env):
    _look(first=True)
    env.panes[env.tab.id], env.at_break = RUNS, False
    _look()
    assert env.sent == []
    env.at_break = True
    _look()
    assert _told_tabs(env) == [env.tab.id] and env.moves == []


def test_a_message_the_gate_refused_is_not_counted(env):
    env.stage = Stage.GATED
    _look(first=True)
    _look()
    assert env.tab.lost.sent_count == 0 and env.tab.lost.sent_at is None


def test_the_mark_survives_a_restart_of_the_backend(env):
    _look(first=True)
    state_mod.sessions_meta.clear()
    state_mod.sessions_meta.update(state_mod._load_sessions_meta())
    assert state_mod.sessions_meta[env.tab.id].lost.stop == "r1"


@pytest.mark.parametrize("who", ["tab", "child"])
def test_a_tab_that_could_not_be_told_is_reported_once_and_not_found_again(env, who):
    session_id = env.tab.id if who == "tab" else _child(env)
    if who == "child":
        env.records[env.tab.id].write_text("")             # the parent has nothing to carry on
    meta = state_mod.sessions_meta[session_id]
    _look(first=True)
    meta.lost = replace(meta.lost, sent_count=judgement.SEND_LIMIT, sent_at=time.time() - judgement.UNTAKEN_SEC)
    assert _look()[session_id] == judgement.GIVE_UP
    _look()
    _look()
    assert meta.lost is None and meta.lost_given_up == "r1" and env.sent == []
    if who == "tab":
        assert [sid for sid, _ in env.pushed] == [session_id] and env.told == []
    else:
        assert env.told == [(session_id, "lost")] and env.pushed == []


def test_a_child_waits_for_its_parent_to_be_up_unless_the_parent_waits_for_its_account(env):
    child = _child(env)
    _look(first=True)
    env.gated.add(env.tab.id)
    _look()
    assert _told_tabs(env) == [child]


def test_a_parent_is_started_before_its_child(env):
    child = _child(env)
    _look(first=True)
    _look()
    assert _told_tabs(env) == [env.tab.id]                  # the child waits while its parent is not up
    env.panes[env.tab.id] = RUNS
    env.at_break = False
    _look()
    assert _told_tabs(env) == [env.tab.id, child]


def test_no_more_than_four_tabs_are_started_in_one_look(env):
    for n in range(5):
        env.add(register_session("agent_a", title=f"T{n}").id)
    _look(first=True)
    _look()
    assert len(env.sent) == judgement.WAKE_SLOTS


def test_a_machine_short_of_memory_starts_none(env, monkeypatch):
    monkeypatch.setattr(patrol, "machine_is_short_of_memory", lambda: True)
    _look(first=True)
    _look()
    assert env.sent == [] and env.tab.lost is not None


def test_a_first_message_never_typed_starts_the_new_conversation_on_the_second_look(env):
    env.tab.new_conversation = NewConversationMark("go on with the plan")
    env.gated.add(env.tab.id)
    _look(first=True)
    _look()
    assert env.started_anew == []                           # its account is at its line
    env.gated.clear()
    _look()
    assert env.started_anew == [(env.tab.id, True)] and env.sent == [] and env.tab.lost is None


def test_a_tab_restarted_by_the_operator_is_left_alone(env):
    env.tab.new_conversation = NewConversationMark(None)
    _look(first=True)
    _look()
    assert env.started_anew == [] and env.sent == [] and env.tab.lost is None


def test_a_mark_is_dropped_once_the_tab_is_asked_for_a_new_conversation(env):
    _look(first=True)
    env.tab.new_conversation = NewConversationMark(None)
    assert _look() == {env.tab.id: judgement.DROP}
    assert env.tab.lost is None and env.sent == []


def test_a_claude_gone_again_before_it_answered_is_told_again(env):
    _look(first=True)
    _look()
    _append(env, message_row("c8", "r1", "user", env.sent[0][1], iso(time.time())))
    env.tab.lost = replace(env.tab.lost, sent_at=time.time() - judgement.UNTAKEN_SEC)
    _look()
    assert _told_tabs(env) == [env.tab.id, env.tab.id] and env.tab.lost.sent_count == 2
