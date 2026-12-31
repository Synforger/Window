"""Whether a config folder is signed in and until when, read from `claude auth status`
(`tab_stop/login_status.py`). The command is a script of the test's own that stands in for Claude Code."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import backend.tab_stop.login_status as login_status
from backend._common import config, paths
from backend.error_resume.login_judgement import FolderLogin
from backend.tests.async_run import run
from backend.tests.limit_samples import use_accounts

NOW = datetime(2026, 11, 18, 12, tzinfo=timezone.utc).timestamp()
END = "2026-11-23T17:04:11.789Z"
# Made-up details of the login that must not be kept.
PRIVATE = ("someone@example.com", "Example Organization")
SIGNED_IN = {"loggedIn": True, "loginExpiresAt": END, "email": PRIVATE[0], "orgName": PRIVATE[1]}


@pytest.fixture
def env(tmp_path, monkeypatch, isolated_state):
    """An account with a folder of its own, and a command that prints `env.answer` and notes what it was run with."""
    folder, answer, runs = tmp_path / "claude-work", tmp_path / "answer", tmp_path / "runs"
    folder.mkdir()
    command = tmp_path / "claude"
    code = tmp_path / "code"
    code.write_text("0")
    command.write_text(f'#!/bin/sh\necho "$* $CLAUDE_CONFIG_DIR" >> "{runs}"\ncat "{answer}"\nexit $(cat "{code}")\n')
    command.chmod(0o755)
    use_accounts(monkeypatch, {"work": {"env": {"CLAUDE_CONFIG_DIR": str(folder)}}, "gone": {"env": {
        "CLAUDE_CONFIG_DIR": str(tmp_path / "not-there")}}, "personal": {"env": {}}})
    monkeypatch.setattr(config, "CLAUDE_PATH", str(command), raising=False)
    monkeypatch.setattr(login_status, "_reads", {})
    monkeypatch.setattr(login_status, "_missing_logged", {})

    def say(value, exit_code: int = 0) -> None:
        answer.write_text(value if isinstance(value, str) else json.dumps(value))
        code.write_text(str(exit_code))

    say(SIGNED_IN)
    return SimpleNamespace(folder=folder, say=say,
                           runs=lambda: runs.read_text().splitlines() if runs.is_file() else [])


def test_the_two_values_are_read_from_the_account_s_folder(env):
    login = run(login_status.login_of("work", NOW))
    assert login == FolderLogin(True, datetime(2026, 11, 23, 17, 4, 11, 789000, tzinfo=timezone.utc).timestamp())
    assert env.runs() == [f"auth status {env.folder}"]
    assert login_status.folder_of("work") == str(env.folder) and login_status.folder_of("personal") == ""


def test_an_answer_stands_for_five_minutes(env):
    run(login_status.login_of("work", NOW))
    env.say({"loggedIn": False})
    assert run(login_status.login_of("work", NOW + login_status.READ_EVERY_SEC - 1)).logged_in is True
    assert len(env.runs()) == 1
    assert run(login_status.login_of("work", NOW + login_status.READ_EVERY_SEC)) == FolderLogin(False)
    assert len(env.runs()) == 2


def test_a_signed_out_folder_says_so_with_a_failing_exit_and_is_no_warning(env, caplog):
    env.say({"loggedIn": False}, 1)
    with caplog.at_level(logging.INFO, logger="backend.tab_stop"):
        assert run(login_status.login_of("work", NOW)) == FolderLogin(False)
    assert caplog.records == []


def test_a_failed_command_that_says_it_is_signed_in_is_not_believed(env):
    env.say(SIGNED_IN, 2)
    assert run(login_status.login_of("work", NOW)) is None


def test_a_folder_that_is_not_there_is_not_asked_about(env):
    assert run(login_status.login_of("gone", NOW)) is None and env.runs() == []


@pytest.mark.parametrize("answer", ["not json", "[]", {"loggedIn": "yes"}])
def test_an_answer_that_cannot_be_read_is_not_known(env, answer):
    env.say(answer)
    assert run(login_status.login_of("work", NOW)) is None


@pytest.mark.parametrize("end", [{}, {"loginExpiresAt": "soon"}, {"loginExpiresAt": "2026-11-23T17:04:11"}])
def test_an_answer_without_a_readable_end_is_logged_once_a_day(env, caplog, end):
    env.say({"loggedIn": True, **end})
    with caplog.at_level(logging.INFO, logger="backend.tab_stop"):
        for later in (0, login_status.READ_EVERY_SEC, 2 * login_status.READ_EVERY_SEC):
            assert run(login_status.login_of("work", NOW + later)) == FolderLogin(True)
        assert len(caplog.records) == 1
        run(login_status.login_of("work", NOW + 86400))
    assert len(caplog.records) == 2 and len(env.runs()) == 4


@pytest.mark.parametrize("answer", [SIGNED_IN, {"loggedIn": True, "email": PRIVATE[0]}, f"Email: {PRIVATE[0]}"])
def test_nothing_else_the_command_printed_is_logged_or_kept(env, caplog, answer):
    env.say(answer)
    with caplog.at_level(logging.DEBUG):
        read = run(login_status.login_of("work", NOW))
    kept = caplog.text + repr(read) + "".join(
        path.read_text(errors="replace") for path in paths.DATA_DIR.rglob("*") if path.is_file())
    assert not any(private in kept for private in PRIVATE)
