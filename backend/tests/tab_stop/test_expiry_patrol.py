"""Once a day the backend asks Claude Code, account by account, when each stored login ends and warns about one that is near
(`tab_stop/expiry_patrol.py`). Only the start of the command and the push are replaced."""
from __future__ import annotations

import logging
import subprocess
from datetime import datetime
from types import SimpleNamespace

import pytest

import backend.tab_stop.alert_patrol as alert_patrol
import backend.tab_stop.expiry_patrol as patrol
from backend._common import config, paths
from backend.tests.async_run import run

# What the status command prints about an account, with made-up details of the login that must not be kept.
PRIVATE = ("someone@example.com", "Example Organization")
ENDING = (f"Login method: Claude account\nEmail: {PRIVATE[0]}\nOrganization: {PRIVATE[1]}\n"
          "Sign-in ends: between 2026-11-20 and 2026-11-23 (2026-11-23T17:04:11.000Z)\n")


def at(day: int, hour: int = 12) -> float:
    return datetime(2026, 11, day, hour).timestamp()


@pytest.fixture
def env(tmp_path, monkeypatch, isolated_state):
    env = SimpleNamespace(runs=[], pushed=[], answer=ENDING, exit=0, tmp_path=tmp_path,
                          accounts={"personal": {"display_name": "個人", "env": {}}})

    async def _run(argv, timeout_sec, *, env=None, **_kw):
        state.runs.append(SimpleNamespace(argv=argv, env=env, timeout_sec=timeout_sec))
        if isinstance(state.answer, BaseException):
            raise state.answer
        return subprocess.CompletedProcess(argv, state.exit, state.answer, f"error for {PRIVATE[0]}")

    async def _push(message, title=None, session_id=None, **_kw):
        state.pushed.append(message)
    state = env
    monkeypatch.setattr(patrol, "run_check_process", _run)
    monkeypatch.setattr(alert_patrol, "broadcast_push", _push)
    monkeypatch.setattr(config, "_accounts", lambda: state.accounts)
    return env


def test_the_command_is_run_once_a_day_for_an_account_also_after_a_restart(env):
    for when in (at(18, 10), at(18, 11), at(18, 23)):
        run(patrol.tick(when))
    assert [call.argv for call in env.runs] == [["/usr/bin/true", "auth", "status", "--text"]]
    assert env.pushed == ["個人: 11/20 から切れます。/login してください"]
    run(patrol.tick(at(19, 10)))
    assert len(env.runs) == 2 and len(env.pushed) == 1


def test_nothing_is_run_before_the_day_has_begun(env):
    run(patrol.tick(at(18, 3)))
    assert env.runs == []
    run(patrol.tick(at(18, 9)))
    assert len(env.runs) == 1


def test_the_account_s_own_folder_is_asked_with_no_api_key(env, monkeypatch):
    folder = env.tmp_path / "claude-work"
    folder.mkdir()
    env.accounts = {"personal": {"env": {}},
                    "work": {"env": {"CLAUDE_CONFIG_DIR": str(folder), "ANTHROPIC_API_KEY": "sk-from-settings"}},
                    "gone": {"env": {"CLAUDE_CONFIG_DIR": str(env.tmp_path / "not-there")}}}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-from-backend")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "token")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/somewhere/else")
    run(patrol.tick(at(18)))
    assert [call.env.get("CLAUDE_CONFIG_DIR") for call in env.runs] == [None, str(folder)]
    assert not any(name in call.env for call in env.runs for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"))
    assert all(call.timeout_sec > 0 for call in env.runs)


def test_each_account_of_one_login_is_asked_once_a_day(env, monkeypatch):
    env.accounts = {"personal": {"env": {}}, "twin": {"env": {}}}
    monkeypatch.setattr("backend.tab_stop.expiry_alert.read_logins", lambda: {"personal": "one", "twin": "one"})
    run(patrol.tick(at(18, 10)))
    run(patrol.tick(at(18, 11)))
    assert len(env.runs) == 2 and len(env.pushed) == 1


@pytest.mark.parametrize("answer, exit_code", [
    (ENDING, 1),
    (subprocess.TimeoutExpired(["claude"], 1.0), 0),
    (FileNotFoundError("claude"), 0),
])
def test_a_command_that_fails_warns_nobody_and_is_tried_the_next_day(env, caplog, answer, exit_code):
    env.answer, env.exit = answer, exit_code
    with caplog.at_level(logging.INFO, logger="backend.tab_stop"):
        run(patrol.tick(at(18, 10)))
        run(patrol.tick(at(18, 11)))
    assert len(env.runs) == 1 and env.pushed == []
    assert len([record for record in caplog.records if "account=personal" in record.getMessage()]) == 1
    env.answer, env.exit = ENDING, 0
    run(patrol.tick(at(19, 10)))
    assert len(env.pushed) == 1


@pytest.mark.parametrize("exit_code", [0, 1])
def test_nothing_the_command_printed_is_logged_or_kept(env, caplog, exit_code):
    env.exit = exit_code
    with caplog.at_level(logging.DEBUG):
        run(patrol.tick(at(18)))
    kept = caplog.text + "".join(path.read_text() for path in paths.DATA_DIR.rglob("*") if path.is_file())
    assert env.runs and not any(private in kept for private in (*PRIVATE, "Login method"))
    assert not any(private in body for body in env.pushed for private in PRIVATE)
