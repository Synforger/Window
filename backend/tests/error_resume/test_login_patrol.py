"""The login resume carries on the tabs a lapsed login stopped, one in a look, once their config folder is signed in
again (`error_resume/login_patrol.py`). The records are real files; the status command, the message sent and what is read
of the process table and the terminal are replaced."""
from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import backend.account_hold.hold_mail as hold_mail
import backend.error_resume.error_patrol as error_patrol
import backend.error_resume.error_sensors as error_sensors
import backend.error_resume.login_patrol as patrol
import backend.error_resume.login_sensors as sensors
import backend.tab_stop.expiry_patrol as expiry_patrol
import backend.tab_stop.login_status as login_status
from backend._common import state as state_mod
from backend._common.state import SleepMark, register_session
from backend.account_fallback.fallback_sensors import TabBreak
from backend.error_resume.error_envelope import LOGIN_RESUME_WORDS, login_resume_envelope, resume_envelope
from backend.jsonl.jsonl_predicates import CLIENT_NOTICE_OPENING
from backend.sleep.record_facts import ErrorStop
from backend.terminal.pty_discover import ClaudeLook
from backend.terminal.receipt import Stage
from backend.tests.async_run import run
from backend.tests.error_resume.samples import error_row, prompt, said
from backend.tests.limit_samples import use_accounts

STATUS = [["/usr/bin/true", "auth", "status"]]


@pytest.fixture
def env(tmp_path, monkeypatch, isolated_state):
    """Accounts `a` and `b`, each with a config folder of its own, both signed in until tomorrow."""
    folders = {name: tmp_path / f"claude-{name}" for name in ("a", "b")}
    for folder in folders.values():
        folder.mkdir()
    use_accounts(monkeypatch, {name: {"env": {"CLAUDE_CONFIG_DIR": str(folder)}} for name, folder in folders.items()})
    now = time.time()
    env = SimpleNamespace(now=now, tmp_path=tmp_path, folders=folders, records={}, sent=[], runs=[], at_line=set(),
                          blocked_by=(), words="", claude=True,
                          ends={str(folder): now + 86400 for folder in folders.values()},
                          behaviour="answers", stage=Stage.DELIVERED)
    monkeypatch.setattr(error_sensors.jsonl_watcher, "get_jsonl_for", lambda sid: env.records.get(sid))
    monkeypatch.setattr(sensors, "look_for_claude", lambda _sid: ClaudeLook(99 if env.claude else None))
    monkeypatch.setattr(sensors, "read_tab_break", lambda _sid: TabBreak(None, env.blocked_by))
    monkeypatch.setattr(sensors, "read_input_box", lambda _sid: env.words)
    monkeypatch.setattr(sensors, "takes_asks", lambda _sid: False)
    monkeypatch.setattr(sensors, "read_all_rate_limits_tail", lambda: [])
    monkeypatch.setattr(hold_mail, "account_to_run_on",
                        lambda meta, _rows, _rules, _now: None if meta.account_id in env.at_line else meta.account_id)
    monkeypatch.setattr(login_status, "_reads", {})
    monkeypatch.setattr(login_status, "_missing_logged", {})
    monkeypatch.setattr(patrol, "_not_typed", set())

    async def _status(argv, timeout_sec, *, env: dict, **_kw):
        state.runs.append(argv)
        end = state.ends[env["CLAUDE_CONFIG_DIR"]]
        said_end = {} if end is None else {
            "loginExpiresAt": datetime.fromtimestamp(end, tz=timezone.utc).isoformat().replace("+00:00", "Z")}
        return subprocess.CompletedProcess(argv, 0, json.dumps({"loggedIn": True, **said_end}), "")
    state = env
    monkeypatch.setattr(expiry_patrol, "run_check_process", _status)

    async def _send(session_id, text):
        env.sent.append((session_id, text))
        if env.stage is Stage.DELIVERED:
            _take(env, session_id, text)
        return env.stage
    monkeypatch.setattr(patrol, "send_to_tab", _send)
    return env


def _write(env, sid: str, *rows: dict) -> None:
    with env.records[sid].open("a") as fh:
        fh.write("".join(json.dumps(row) + "\n" for row in rows))


def _stopped(env, account: str = "a", *, uuid: str = "e1", ago: float = 600, title: str = "Tab", **fields):
    """A tab of `account` whose conversation ends in the login error `ago` seconds ago."""
    tab = register_session("agent_a", title=title, account_id=account, **fields)
    env.records[tab.id] = env.tmp_path / f"{tab.id}.jsonl"
    _write(env, tab.id, prompt("go", env.now - ago - 60),
           error_row(uuid, env.now - ago, error="authentication_failed"))
    return tab


def _take(env, sid: str, text: str) -> None:
    """The rows the typed message leaves: itself, then what the tab says to it."""
    at = time.time() + 0.001
    reply = {"answers": [said("on it", at)],
             "fails": [error_row(f"again-{len(env.sent)}", at, error="authentication_failed")],
             "silent": []}[env.behaviour]
    _write(env, sid, prompt(text, at), *reply)


def _looks(count: int = 6) -> list[str | None]:
    return [run(patrol.tick()) for _ in range(count)]


def _sent_to(env) -> list[str]:
    return [session_id for session_id, _text in env.sent]


def test_the_tab_is_sent_the_clients_message(env):
    tab = _stopped(env)
    assert run(patrol.tick()) == tab.id
    [(_session_id, text)] = env.sent
    assert text.splitlines()[0] == CLIENT_NOTICE_OPENING and LOGIN_RESUME_WORDS in text
    assert '<login-resume error="authentication_failed">' in text
    assert tab.login_resumed.stop == "e1" and tab.login_resumed.folder == str(env.folders["a"])


def test_tabs_stopped_in_a_row_are_told_one_in_a_look_the_newest_first_and_each_once(env):
    old, new, middle = (_stopped(env, ago=ago) for ago in (900, 300, 600))
    assert _looks(1) == [new.id] and _sent_to(env) == [new.id]
    assert _looks() == [middle.id, old.id, None, None, None, None]
    assert _sent_to(env) == [new.id, middle.id, old.id]


def test_a_revoked_login_whose_end_stays_ahead_is_typed_on_once_in_all(env):
    env.behaviour = "fails"
    for ago in (900, 600, 300):
        _stopped(env, ago=ago)
    _looks()
    assert len(env.sent) == 1
    assert [tab.login_resumed.failed for tab in state_mod.sessions_meta.values() if tab.login_resumed] == [True]
    env.ends[str(env.folders["a"])] += 3600          # signed in again
    login_status._reads.clear()
    env.behaviour = "answers"
    _looks()
    assert len(env.sent) == 4 and len(set(_sent_to(env))) == 3


def test_a_message_not_yet_answered_holds_the_others_of_its_folder(env):
    env.behaviour = "silent"
    _stopped(env, ago=600)
    _stopped(env, ago=300)
    _looks()
    assert len(env.sent) == 1


def test_one_folder_lapsed_is_not_answered_by_the_answers_of_the_other(env):
    env.ends[str(env.folders["a"])] = env.now - 3600          # `a` is still signed out
    lapsed = _stopped(env, "a")
    working = register_session("agent_a", title="B", account_id="b")
    env.records[working.id] = env.tmp_path / "b.jsonl"
    _write(env, working.id, prompt("go", env.now - 30), said("fine", env.now - 20))
    assert _looks() == [None] * 6 and env.sent == []
    assert lapsed.login_resumed is None


def test_the_status_command_is_never_run_while_no_tab_stands_at_a_login_error(env):
    for error in ("billing_error", "model_not_found"):
        tab = register_session("agent_a", title=error, account_id="a")
        env.records[tab.id] = env.tmp_path / f"{error}.jsonl"
        _write(env, tab.id, error_row("x", env.now - 60, error=error))
    fine = register_session("agent_a", title="fine", account_id="b")
    env.records[fine.id] = env.tmp_path / "fine.jsonl"
    _write(env, fine.id, prompt("go", env.now - 30), said("fine", env.now - 20))
    assert _looks() == [None] * 6 and env.runs == []


def test_stops_nothing_would_carry_on_ask_nothing_either(env):
    _stopped(env, ago=25 * 3600)
    _stopped(env).held_at = env.now
    assert _looks() == [None] * 6 and env.runs == []


def test_only_the_folder_with_a_stop_is_asked_and_once_in_five_minutes(env, monkeypatch):
    env.ends[str(env.folders["a"])] = env.now - 3600
    _stopped(env, "a")
    _looks()
    assert env.runs == STATUS
    real = time.time
    monkeypatch.setattr(patrol.time, "time", lambda: real() + login_status.READ_EVERY_SEC)
    run(patrol.tick())
    assert env.runs == STATUS * 2


def test_a_sleeping_tab_is_typed_to_without_reading_a_terminal(env):
    tab = _stopped(env)
    tab.sleep = SleepMark(claude_sid="c1", record=str(env.records[tab.id]), slept_at=int(env.now), account_id="a")
    env.words, env.blocked_by = None, ("turn_open",)
    assert run(patrol.tick()) == tab.id


def test_a_tab_with_no_claude_is_typed_to(env):
    tab = _stopped(env)
    env.claude, env.words = False, None
    assert run(patrol.tick()) == tab.id


@pytest.mark.parametrize("blocked_by", [("turn_open",), ("permission_open",), ("voice_call",)])
def test_a_tab_answering_at_a_permission_window_or_on_a_call_waits(env, blocked_by):
    tab = _stopped(env)
    env.blocked_by = blocked_by
    assert _looks(2) == [None, None] and tab.login_resumed is None
    env.blocked_by = ()
    assert run(patrol.tick()) == tab.id


@pytest.mark.parametrize("blocked_by", [("cron_scheduled",), ("wakeup_scheduled",), ("processes_running",),
                                        ("rolling_over",)])
def test_a_booking_a_background_command_or_a_rollover_does_not_hold_the_message(env, blocked_by):
    tab = _stopped(env)
    env.blocked_by = blocked_by
    assert run(patrol.tick()) == tab.id


@pytest.mark.parametrize("words", ["half a sentence", None])
def test_words_in_the_input_box_hold_the_message(env, words):
    tab = _stopped(env)
    env.words = words
    assert run(patrol.tick()) is None
    env.words = ""
    assert run(patrol.tick()) == tab.id


def test_an_account_at_its_line_gets_no_message_and_no_mark_until_the_line_is_down(env):
    tab = _stopped(env)
    env.at_line = {"a"}
    assert _looks(2) == [None, None] and tab.login_resumed is None and env.runs == []
    env.at_line = set()
    assert run(patrol.tick()) == tab.id


def test_the_usage_is_read_again_right_before_typing(env, monkeypatch):
    tab = _stopped(env)
    reads = []

    def _account(meta, _rows, _rules, _now):
        reads.append(meta.id)
        return meta.account_id if len(reads) == 1 else None
    monkeypatch.setattr(hold_mail, "account_to_run_on", _account)
    assert run(patrol.tick()) is None and env.sent == [] and reads == [tab.id, tab.id]


@pytest.mark.parametrize("fallback_from, told", [(None, False), ("b", True)])
def test_a_tab_is_not_moved_off_its_account_for_the_message_but_may_go_back_to_its_own(env, monkeypatch,
                                                                                    fallback_from, told):
    tab = _stopped(env, "a")
    tab.fallback_from = fallback_from
    monkeypatch.setattr(hold_mail, "account_to_run_on", lambda *_args: "b")
    assert run(patrol.tick()) == (tab.id if told else None)
    if told:
        assert tab.login_resumed.folder == str(env.folders["b"])          # the folder it answers from


def test_a_tab_moved_to_another_account_is_judged_on_that_folder(env):
    env.ends[str(env.folders["a"])] = env.now - 3600
    tab = _stopped(env, "a")
    tab.account_id = "b"
    assert run(patrol.tick()) == tab.id and tab.login_resumed.folder == str(env.folders["b"])


def test_a_tab_that_got_a_prompt_since_the_stop_is_left_alone(env):
    tab = _stopped(env)
    _write(env, tab.id, prompt("I ran /login", env.now - 30), said("back", env.now - 20))
    assert _looks() == [None] * 6 and env.sent == []


@pytest.mark.parametrize("changes", [{"owes_carry_on": True}, {"kept_messages": ["a kept message"]}])
def test_a_tab_owed_another_message_is_left_to_it(env, changes):
    tab = _stopped(env)
    for name, value in changes.items():
        setattr(tab, name, value)
    assert _looks(2) == [None, None] and env.sent == []


def test_the_error_of_a_warm_is_not_a_stop_to_carry_on(env):
    tab = register_session("agent_a", title="warm", account_id="a")
    env.records[tab.id] = env.tmp_path / "warm.jsonl"
    warm = f'{CLIENT_NOTICE_OPENING}\n<cache-warm n="1" of="4">\nReply with exactly: warm-ok\n</cache-warm>'
    _write(env, tab.id, prompt(warm, env.now - 60), error_row("w1", env.now - 50, error="authentication_failed"))
    assert _looks(2) == [None, None] and env.runs == []


def test_a_message_that_did_not_get_in_is_tried_again_and_does_not_keep_the_others_waiting(env):
    old, new = _stopped(env, ago=600), _stopped(env, ago=300)
    env.stage = Stage.NOT_TYPED
    assert run(patrol.tick()) is None and _sent_to(env) == [new.id] and new.login_resumed is None
    env.stage = Stage.DELIVERED
    assert run(patrol.tick()) == old.id
    assert run(patrol.tick()) == new.id


def test_a_message_the_gate_refused_takes_the_mark_back_and_the_next_tab_is_tried(env):
    old, new = _stopped(env, ago=600), _stopped(env, ago=300)
    env.stage = Stage.GATED
    assert run(patrol.tick()) is None and _sent_to(env) == [new.id, old.id]
    assert new.login_resumed is None and old.login_resumed is None


def test_a_message_that_may_be_in_the_tab_is_not_typed_again(env):
    _stopped(env)
    env.stage = Stage.MAYBE_TYPED
    _looks()
    assert len(env.sent) == 1


def test_the_mark_is_saved_before_the_typing_and_read_back_after_a_restart(env, monkeypatch):
    tab = _stopped(env)
    saved = []

    async def _killed(session_id, _text):
        saved.append(state_mod._load_sessions_meta()[session_id].login_resumed)
        raise RuntimeError("the backend was killed while typing")
    monkeypatch.setattr(patrol, "send_to_tab", _killed)
    with pytest.raises(RuntimeError):
        run(patrol.tick())
    assert saved[0] is not None and saved[0] == tab.login_resumed
    state_mod.sessions_meta.clear()
    state_mod.sessions_meta.update(state_mod._load_sessions_meta())
    assert state_mod.sessions_meta[tab.id].login_resumed == saved[0]
    assert run(patrol.tick()) is None


def test_the_error_resume_s_round_looks_at_the_logins_even_when_its_own_look_fails(env, monkeypatch):
    _stopped(env)

    async def _broken():
        raise RuntimeError("boom")
    monkeypatch.setattr(error_patrol, "tick", _broken)
    run(error_patrol._round())
    assert len(env.sent) == 1 and LOGIN_RESUME_WORDS in env.sent[0][1]


def test_the_screen_reads_the_messages_that_carry_a_tab_on_as_the_client_s():
    source = (Path(__file__).resolve().parents[3] / "frontend/src/features/chat/agentMessage.js").read_text()
    pattern = re.search(r"^const NOTICE = /(.*)/$", source, re.MULTILINE).group(1).replace(r"\/", "/")
    stop = ErrorStop(uuid="e1", at=0.0, error="authentication_failed", cause="", words="Please run /login")
    for tag, message in (("login-resume", login_resume_envelope(stop)), ("api-error-resume", resume_envelope(stop, 0))):
        found = re.match(pattern, message.split("\n", 1)[1])
        assert found and found.group(1) == tag
