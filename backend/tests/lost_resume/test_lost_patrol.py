"""The lost resume patrol (`lost_resume/lost_patrol.py`): a tab cut off in the middle of its work is found, started and
told once, and reported to its parent or the operator when it cannot be told. tmux, the typing, the account move and the
push are stood in for; the record and the tab list are real."""
from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

import backend.account_hold.hold_continue as hold_continue
import backend.account_hold.hold_resume as hold_resume
import backend.lost_resume.lost_patrol as patrol
import backend.lost_resume.lost_sensors as sensors
import backend.terminal.new_conversation as new_conversation
import backend.terminal.routes as terminal_routes
from backend._common import state as state_mod
from backend._common.new_conversation_mark import NewConversationMark
from backend._common.state import SessionDef, SleepMark, register_session
from backend.accounts.tab_claim import claimed
from backend.jsonl.jsonl_predicates import lost_stop_told
from backend.lost_resume import lost_judgement as judgement
from backend.sleep.sleep_judgement import SleepFacts
from backend.terminal.pty_discover import ClaudeLook, PaneState
from backend.terminal.receipt import Stage
from backend.tests.async_run import run
from backend.tests.limit_samples import iso, message_row, use_accounts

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
                          stage=Stage.DELIVERED, gated=set(), tmp=tmp_path, agent_folder=agent_folder, answering=False,
                          unmovable=set(), shell_asked=[])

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
    monkeypatch.setattr(sensors, "shell_runs_command", lambda sid: env.shell_asked.append(sid) or False)
    monkeypatch.setattr(sensors, "look_for_claude", lambda _sid: ClaudeLook(pid=4242))
    monkeypatch.setattr(sensors, "claude_started_at", lambda _pid: time.time())
    monkeypatch.setattr(sensors, "gather", lambda *_, **__: SleepFacts(
        claude_running=True, turn_open=env.answering, foreign_processes=() if env.at_break else ("zsh",)))
    monkeypatch.setattr(sensors, "account_to_run_on", lambda meta, *_: None if meta.id in env.gated else "personal")
    monkeypatch.setattr(sensors, "account_of", lambda _meta: "personal")
    monkeypatch.setattr(patrol, "read_all_rate_limits_tail", lambda: [])
    monkeypatch.setattr(patrol, "read_hold_rules", lambda: {})
    monkeypatch.setattr(patrol, "machine_is_short_of_memory", lambda: False)
    monkeypatch.setattr(patrol, "_wakes", patrol.new_wake_line())
    monkeypatch.setattr(patrol, "_sending", {})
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
        return session_id not in env.unmovable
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
    """One look, and everything it began carried to its end."""
    async def _once():
        acted = await patrol.tick(first=first)
        await _to_the_end()
        return acted
    return run(_once())


async def _to_the_end() -> None:
    """Wait for every task but this one, those the ending ones start too."""
    idle = 0
    while idle < 3:             # what runs when a task ends comes a turn of the loop later, and may start another
        await asyncio.sleep(0)
        if others := asyncio.all_tasks() - {asyncio.current_task()}:
            await asyncio.wait(others)
            idle = 0
        else:
            idle += 1


async def _until(happened, cap_sec: float = 10.0) -> None:
    """Wait until `happened()`, for `cap_sec` at most: the assertion that follows says what did not happen."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + cap_sec
    while not happened() and loop.time() < deadline:
        await asyncio.sleep(0.005)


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


def test_a_child_is_started_as_soon_as_its_parent_is_up_and_not_before(env, monkeypatch):
    child = _child(env)
    order = []

    async def _send(session_id, text):
        order.append(f"start {session_id}")
        await asyncio.sleep(0.01)
        order.append(f"up {session_id}")
        return Stage.DELIVERED
    monkeypatch.setattr(patrol, "send_to_tab", _send)
    _look(first=True)
    _look()
    assert order == [f"start {env.tab.id}", f"up {env.tab.id}", f"start {child}", f"up {child}"]


@pytest.mark.parametrize("why", ["not moved", "not typed"])
def test_a_parent_that_could_not_be_started_does_not_hold_its_child(env, why):
    child = _child(env)
    if why == "not moved":
        env.unmovable.add(env.tab.id)
    else:
        env.stage = Stage.NOT_TYPED
    _look(first=True)
    _look()
    assert child in _told_tabs(env)


def test_the_next_tab_is_started_as_soon_as_a_start_ends(env, monkeypatch):
    for n in range(5):
        env.add(register_session("agent_a", title=f"T{n}").id)
    _look(first=True)

    async def _once():
        let_go = asyncio.Event()

        async def _send(session_id, text):
            env.sent.append((session_id, text))
            await let_go.wait()
            return Stage.DELIVERED
        monkeypatch.setattr(patrol, "send_to_tab", _send)
        await patrol.tick()
        await _until(lambda: len(env.sent) >= judgement.WAKE_SLOTS)
        await asyncio.sleep(0.05)                           # a fifth start would show by now
        held = len(env.sent)
        let_go.set()
        await _to_the_end()
        return held
    assert run(_once()) == judgement.WAKE_SLOTS             # no more than four at once
    assert len(env.sent) == 6                               # the rest without waiting for the next look


def _more_tabs(env, count: int) -> list[str]:
    """`count` more tabs cut off, each stopped later than the first."""
    ids = []
    for n in range(count):
        session_id = register_session("agent_a", title=f"T{n}").id
        env.add(session_id)
        ids.append(session_id)
    return ids


def test_tabs_that_cannot_be_moved_do_not_keep_the_others_from_starting(env):
    newer = _more_tabs(env, judgement.WAKE_SLOTS)
    for n, session_id in enumerate(newer):
        _cut_off(env.records[session_id], env.now + 10 + n)
    env.unmovable.update(newer)
    _look(first=True)
    _look()
    assert _told_tabs(env) == [env.tab.id]
    env.tab.lost = replace(env.tab.lost, sent_at=None, sent_count=0)
    env.moves.clear()
    _look()
    assert env.moves[0][0] == env.tab.id                    # those that could not be started go behind


def test_a_tab_stopped_at_a_line_while_it_stood_in_the_line_is_not_moved_or_started(env, monkeypatch):
    others = _more_tabs(env, judgement.WAKE_SLOTS)
    for n, session_id in enumerate(others):
        _cut_off(env.records[session_id], env.now + 10 + n)          # they stand ahead of the first tab
    _look(first=True)

    async def _send(session_id, text):
        env.sent.append((session_id, text))
        _stop_at_a_line(env, env.tab)
        return Stage.DELIVERED
    monkeypatch.setattr(patrol, "send_to_tab", _send)
    _look()
    assert env.tab.id not in _told_tabs(env) and env.tab.id not in [sid for sid, _ in env.moves]


def _stop_at_a_line(env, meta: SessionDef) -> None:
    """The tab as the account hold leaves it: asleep, marked, and owed a message to carry on."""
    meta.sleep = SleepMark(claude_sid=meta.id, record=str(env.records[meta.id]), slept_at=int(env.now))
    meta.held_at, meta.owes_carry_on = env.now, True


@pytest.mark.parametrize("who", ["patrol", "screen"])
def test_a_tab_stopped_at_a_line_and_continued_is_told_once(env, monkeypatch, who):
    use_accounts(monkeypatch, {"personal": {"display_name": "Personal", "env": {}}})
    env.tab.account_id = "personal"

    async def _send(session_id, text, **_):
        env.sent.append((session_id, text))
        return Stage.DELIVERED
    monkeypatch.setattr(hold_continue, "send_to_tab", _send)
    monkeypatch.setattr(hold_continue, "read_all_rate_limits_tail", lambda: [])
    _look(first=True)
    _stop_at_a_line(env, env.tab)
    _look()
    assert env.sent == []
    if who == "patrol":
        run(hold_resume.resume_on_home([], {}, time.time()))
    else:
        run(hold_continue.continue_account("personal"))
    assert env.tab.held_at is None and env.tab.sleep is not None
    _look()
    _look()
    assert [lost_stop_told(text) for _, text in env.sent] == ["r1"]


def test_a_send_that_takes_long_does_not_hold_the_look(env, monkeypatch):
    other = _more_tabs(env, 1)[0]
    _look(first=True)
    env.panes[env.tab.id] = env.panes[other] = RUNS

    async def _once():
        let_go = asyncio.Event()

        async def _send(session_id, text):
            env.sent.append((session_id, text))
            await let_go.wait()
            return Stage.DELIVERED
        monkeypatch.setattr(patrol, "send_to_tab", _send)
        await asyncio.wait_for(patrol.tick(), 5)
        await _until(lambda: len(env.sent) >= 2)
        told = sorted(_told_tabs(env))
        await asyncio.wait_for(patrol.tick(), 5)            # the ones being told are left to their sends
        await asyncio.sleep(0.05)
        let_go.set()
        await _to_the_end()
        return told
    assert run(_once()) == sorted([env.tab.id, other])
    assert len(env.sent) == 2


def test_a_tab_the_account_hold_stopped_is_left_stopped(env):
    _look(first=True)
    env.tab.sleep = SleepMark(claude_sid=env.tab.id, record=str(env.records[env.tab.id]), slept_at=int(env.now))
    env.tab.held_at = env.now
    _look()
    assert env.sent == [] and env.tab.lost is not None


def test_tmux_is_not_asked_about_a_tab_that_is_left_alone_anyway(env, monkeypatch):
    env.tab.sleep = SleepMark(claude_sid=env.tab.id, record=str(env.records[env.tab.id]), slept_at=int(env.now))
    held, owed_launch, old, asks = _more_tabs(env, 4)
    state_mod.sessions_meta[held].held_at = env.now
    state_mod.sessions_meta[owed_launch].launch_owed = True
    past = env.now - judgement.MAX_AGE_SEC - 600
    os.utime(env.records[old], (past, past))
    monkeypatch.setattr(sensors, "takes_asks", lambda sid: sid == asks)
    child = _child(env)
    memo_of_child = env.agent_folder / "pages" / child / "memo.md"
    memo_of_child.write_text("- 状態: 完了\n", encoding="utf-8")
    _look(first=True)
    assert env.shell_asked == []


def test_a_tab_answering_the_message_is_waited_for_after_the_last_try(env):
    _look(first=True)
    _look()
    _append(env, message_row("c8", "r1", "user", env.sent[0][1], iso(time.time())))
    env.panes[env.tab.id], env.at_break, env.answering = RUNS, False, True
    env.tab.lost = replace(env.tab.lost, sent_count=judgement.SEND_LIMIT, sent_at=time.time() - judgement.UNTAKEN_SEC)
    _look()
    assert env.tab.lost is not None and env.pushed == [] and env.tab.lost_given_up is None


def _spent(env, session_id: str, *, found_ago: float = 0) -> SessionDef:
    """The tab `session_id` marked and told as often as it may be."""
    meta = state_mod.sessions_meta[session_id]
    meta.lost = replace(meta.lost, sent_count=judgement.SEND_LIMIT, sent_at=time.time() - judgement.UNTAKEN_SEC,
                        found_at=time.time() - found_ago)
    return meta


def test_a_parent_that_cannot_be_told_now_is_told_at_a_later_look(env, monkeypatch):
    child = _child(env)
    env.records[env.tab.id].write_text("")
    _look(first=True)
    meta = _spent(env, child)
    answers = [False, True]

    async def _tell(told, mark, reason):
        env.told.append((told.id, reason))
        return answers.pop(0)
    monkeypatch.setattr(patrol, "tell_parent", _tell)
    _look()
    assert meta.lost is not None and meta.lost_given_up is None and env.pushed == []
    _look()
    assert meta.lost is None and meta.lost_given_up == "r1" and len(env.told) == 2 and env.pushed == []


def test_the_operator_is_told_when_the_parent_could_not_be_for_a_day(env, monkeypatch):
    child = _child(env)
    env.records[env.tab.id].write_text("")
    _look(first=True)
    meta = _spent(env, child, found_ago=judgement.GIVE_UP_SEC)

    async def _tell(told, mark, reason):
        return False
    monkeypatch.setattr(patrol, "tell_parent", _tell)
    _look()
    _look()
    assert [sid for sid, _ in env.pushed] == [child] and meta.lost is None and meta.lost_given_up == "r1"


def test_a_parent_told_of_this_stop_already_counts_as_told(env, monkeypatch):
    child = _child(env)
    env.records[env.tab.id].write_text("")
    _look(first=True)
    meta = _spent(env, child)

    async def _tell(told, row_at, reason):
        told.stop_told_at = row_at                          # as `tell_parent` leaves it when the stop was told
        return False
    monkeypatch.setattr(patrol, "tell_parent", _tell)
    _look()
    assert meta.lost is None and meta.lost_given_up == "r1" and env.pushed == []


def test_the_operator_is_not_told_twice_when_the_backend_stops_half_way(env, monkeypatch):
    _look(first=True)
    _spent(env, env.tab.id)

    async def _stopped(body, _title, session_id):
        env.pushed.append((session_id, body))
        raise asyncio.CancelledError
    monkeypatch.setattr(patrol, "broadcast_push", _stopped)
    with pytest.raises(asyncio.CancelledError):
        _look()
    state_mod.sessions_meta.clear()
    state_mod.sessions_meta.update(state_mod._load_sessions_meta())
    _look()
    meta = state_mod.sessions_meta[env.tab.id]
    assert len(env.pushed) == 1 and meta.lost is None and meta.lost_given_up == "r1"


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


# --- a new conversation that never starts ---

def _owed(env, meta: SessionDef | None = None) -> SessionDef:
    """The tab left with a new conversation still to be opened, as a rollover cut off half way leaves it."""
    meta = meta or env.tab
    meta.new_conversation = NewConversationMark("go on with the plan")
    state_mod.save_sessions_meta()
    return meta


def _age_the_try(meta: SessionDef) -> None:
    mark = meta.new_conversation
    meta.new_conversation = replace(mark, tried_at=mark.tried_at - judgement.UNTAKEN_SEC)


def _try_until_given_up(env, meta: SessionDef) -> None:
    for _ in range(judgement.SEND_LIMIT):
        _look()
        _age_the_try(meta)
    _look()


def test_a_new_conversation_that_never_starts_is_tried_three_times_and_told_once(env):
    meta = _owed(env)
    _look(first=True)
    _look()
    _look()
    assert len(env.started_anew) == 1                       # not again before three minutes are over
    _age_the_try(meta)
    _try_until_given_up(env, meta)
    _look()
    assert len(env.started_anew) == judgement.SEND_LIMIT
    assert [sid for sid, _ in env.pushed] == [meta.id] and "新しい会話" in env.pushed[0][1]
    assert meta.new_conversation.gave_up and meta.new_conversation.first_message == "go on with the plan"


def test_the_tries_of_a_new_conversation_are_counted_over_a_restart_of_the_backend(env, monkeypatch):
    _owed(env)
    _look(first=True)
    for _ in range(judgement.SEND_LIMIT - 1):
        _look()
        _age_the_try(env.tab)
    state_mod.save_sessions_meta()
    state_mod.sessions_meta.clear()
    state_mod.sessions_meta.update(state_mod._load_sessions_meta())
    monkeypatch.setattr(patrol, "_owed_absent", set())
    meta = state_mod.sessions_meta[env.tab.id]
    _look(first=True)
    assert env.pushed == []
    _look()
    _age_the_try(meta)
    _look()
    assert len(env.started_anew) == judgement.SEND_LIMIT and len(env.pushed) == 1


def test_a_new_conversation_tried_for_a_day_is_given_up(env):
    meta = _owed(env)
    _look(first=True)
    _look()
    mark = meta.new_conversation
    meta.new_conversation = replace(mark, first_tried_at=mark.first_tried_at - judgement.GIVE_UP_SEC)
    _look()
    assert len(env.pushed) == 1 and meta.new_conversation.gave_up


def test_the_parent_of_a_child_is_told_of_the_new_conversation_once_it_can_be(env, monkeypatch):
    env.records[env.tab.id].write_text("")
    child = state_mod.sessions_meta[_child(env)]
    _owed(env, child)
    answers = [False, True]

    async def _tell(meta, mark, reason):
        env.told.append((meta.id, reason))
        return answers.pop(0)
    monkeypatch.setattr(patrol, "tell_parent", _tell)
    _look(first=True)
    _try_until_given_up(env, child)
    assert not child.new_conversation.gave_up
    _look()
    _look()
    assert env.told == [(child.id, "new_conversation_failed")] * 2 and env.pushed == []
    assert child.new_conversation.gave_up


# --- a try that typed nothing because the pane could not be read ---

@pytest.mark.parametrize("is_pane_unknown, counted", [(True, 0), (False, 1)], ids=["pane unknown", "claude not up"])
def test_a_message_not_typed_for_an_unknown_pane_is_not_counted(env, monkeypatch, is_pane_unknown, counted):
    async def _send(session_id, text):
        env.sent.append((session_id, text))
        if is_pane_unknown:
            from backend.terminal import pane_refusal  # noqa: PLC0415
            pane_refusal.note(session_id)
        return Stage.NOT_TYPED
    monkeypatch.setattr(patrol, "send_to_tab", _send)
    _look(first=True)
    _look()
    assert env.tab.lost.sent_count == counted and env.tab.lost.sent_at is not None
    _look()
    assert len(env.sent) == 1                               # either way the next try waits its three minutes


@pytest.mark.parametrize("door", ["its own read of the pane", "the typing"])
def test_a_start_that_typed_nothing_for_an_unknown_pane_is_not_counted(env, monkeypatch, door):
    async def _refused(session_id, *_):
        env.sent.append((session_id, door))
        from backend.terminal import pane_refusal  # noqa: PLC0415
        pane_refusal.note(session_id)
        return {"ok": False, "reason": "not_ready"}
    monkeypatch.setattr(patrol, "start_owed_conversation", new_conversation.start_owed_conversation)
    monkeypatch.setattr(new_conversation, "claude_in_pane",
                        lambda _sid: None if door == "its own read of the pane" else False)
    monkeypatch.setattr(new_conversation, "uses_launcher", lambda _sid: True)
    monkeypatch.setattr(terminal_routes, "pty_send", _refused)
    meta = _owed(env)
    _look(first=True)
    _look()
    mark = meta.new_conversation
    assert mark.tries == 0 and mark.tried_at is not None and mark.first_tried_at is not None
    assert len(env.sent) == (1 if door == "the typing" else 0)
    _look()
    assert meta.new_conversation.tried_at == mark.tried_at  # the next try still waits its three minutes

