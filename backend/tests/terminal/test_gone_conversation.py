"""A tab whose conversation record is gone is opened with a new conversation, not with a `claude --resume` that ends at
once; a record that exists anywhere, and one that cannot be told, is resumed as before.

No tmux and no claude: the look at the terminal and its start are replaced, and what would be typed into the new shell is
kept.
"""
from __future__ import annotations

import asyncio
import logging
import os
from types import SimpleNamespace

import pytest

import backend._common.config as config
from backend._common.state import SleepMark
from backend.routes import agent_messages
from backend.tests.async_run import run
from backend.tests.limit_samples import use_accounts
from backend.terminal import input_ready
from backend.terminal import session_resolver as resolver
from backend.terminal.runner import pty_sessions

GONE = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def env(monkeypatch, tmp_path, isolated_state):
    """Two accounts with their own folders of records, an agent with a launcher (`launched`) and one without (`plain`).
    `env.typed` is the command each new terminal was started with."""
    home = tmp_path / "home"
    personal, work = home / ".claude" / "projects", tmp_path / "work" / "projects"
    for folder in (personal / "-cwd", work / "-other"):
        folder.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    use_accounts(monkeypatch, {"personal": {"display_name": "Personal", "env": {}},
                               "work": {"display_name": "Work", "env": {"CLAUDE_CONFIG_DIR": str(tmp_path / "work")}}})
    monkeypatch.setattr(config, "AGENTS", {"plain": {"cwd": "/cwd", "launch_alias": "start-claude"},
                                           "launched": {"cwd": "/cwd", "launch_alias": "launch", "launcher": True}})
    monkeypatch.setattr(config, "CLAUDE_PATH", "claude")
    typed: list[str | None] = []

    async def spawn(_session_id, **options):
        typed.append(options["launch_alias"])
        return SimpleNamespace(exit_event=asyncio.Event())

    monkeypatch.setattr(resolver, "spawn_pty_session", spawn)
    monkeypatch.setattr(resolver, "has_tmux_session", lambda _sid: False)
    monkeypatch.setattr(resolver, "_wake_hook", None)
    monkeypatch.setattr(resolver, "_spawn_hook", None)

    def tab(agent: str = "plain", *, asleep: str | None = None, resume: str | None = None, account: str = "personal"):
        meta = isolated_state.register_session(agent, title="Chat")
        meta.account_id, meta.resume_session_id = account, resume
        if asleep is not None:
            meta.sleep = SleepMark(claude_sid=asleep, record=str(personal / "-cwd" / f"{asleep}.jsonl"), slept_at=1,
                                   account_id=account)
        return meta

    yield SimpleNamespace(tab=tab, typed=typed, personal=personal, work=work, tmp=tmp_path)
    pty_sessions.clear()


def opened(env, meta) -> str | None:
    run(resolver.ensure_pty_session_for(meta.id))
    assert len(env.typed) == 1
    return env.typed[0]


@pytest.mark.parametrize(("agent", "command"), [("plain", "start-claude"), ("launched", None)])
@pytest.mark.parametrize("named", ["asleep", "resume"])
def test_a_tab_whose_record_is_gone_starts_a_new_conversation(env, caplog, named, agent, command):
    meta = env.tab(agent, **{named: GONE})
    with caplog.at_level(logging.INFO):
        assert opened(env, meta) == command
    assert meta.sleep is None and meta.resume_session_id is None and meta.new_conversation is not None
    said = [record.getMessage() for record in caplog.records if "the record is gone" in record.getMessage()]
    assert len(said) == 1
    assert meta.id in said[0] and ("mark=sleep" if named == "asleep" else "mark=resume") in said[0]
    assert str(env.tmp) not in said[0]


def test_an_older_conversation_of_the_tab_is_not_reopened_in_place_of_a_gone_one(env):
    older = "99999999-2222-3333-4444-555555555555"
    (env.personal / "-cwd" / f"{older}.jsonl").write_text("{}\n")
    meta = env.tab("launched", asleep=GONE, resume=older)
    assert opened(env, meta) is None
    assert resolver.reopen_claude_sid(meta.id) is None


@pytest.mark.parametrize("named", ["asleep", "resume"])
def test_a_record_held_by_any_folder_of_records_is_resumed(env, named):
    (env.work / "-other" / f"{GONE}.jsonl").write_text("{}\n")
    meta = env.tab("plain", **{named: GONE})
    assert opened(env, meta) == f"claude --resume {GONE}"
    assert meta.new_conversation is None


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads what the permissions forbid")
@pytest.mark.parametrize("unreadable", ["the folder of the records", "a project folder in it"])
def test_a_folder_that_cannot_be_read_is_not_a_record_that_is_gone(env, unreadable):
    folder = env.work if unreadable == "the folder of the records" else env.work / "-other"
    folder.chmod(0)
    try:
        meta = env.tab("plain", asleep=GONE)
        assert opened(env, meta) == f"claude --resume {GONE}"
        assert meta.sleep is not None
    finally:
        folder.chmod(0o755)


def test_a_link_to_records_that_leads_nowhere_is_not_a_record_that_is_gone(env):
    (env.work / "-other").rmdir()
    env.work.rmdir()
    env.work.symlink_to(env.tmp / "not-mounted")
    meta = env.tab("plain", asleep=GONE)
    assert opened(env, meta) == f"claude --resume {GONE}"


def test_a_tab_moved_when_woken_starts_anew_on_the_account_it_moved_to(env, monkeypatch):
    """A sleeping tab that belongs to another account is moved first, then opened: the gone record does not keep it where
    it was."""
    from backend.accounts import account_move, tab_restart  # noqa: PLC0415

    async def stop(_sid):
        return True

    monkeypatch.setattr(tab_restart, "stop_tab", stop)
    meta = env.tab("launched", asleep=GONE)
    meta.fallback_from, meta.moves_at_break = "work", True

    async def wake(session_id):
        await account_move.move_tab_account(session_id, "work")
        return True

    monkeypatch.setattr(resolver, "_wake_hook", wake)
    assert opened(env, meta) is None
    assert (meta.account_id, meta.fallback_from) == ("work", None)
    assert meta.sleep is None and meta.new_conversation is not None


@pytest.mark.parametrize(("agent", "typed"), [("plain", ["start-claude"]), ("launched", [])])
def test_a_shell_left_by_a_resume_that_ended_is_not_given_the_resume_again(env, monkeypatch, agent, typed):
    """A launcher's tab is left for the message to start; another agent's claude is started at once."""
    keys: list[str] = []
    monkeypatch.setattr(agent_messages, "claude_in_pane", lambda _sid: False)
    monkeypatch.setattr(agent_messages, "tmux_send_keys",
                        lambda _sid, text=None, key=None, enter=False: keys.append(text) or True)

    async def nothing(_sid, **_options):
        return None

    monkeypatch.setattr(agent_messages, "register_claude_when_ready", nothing)
    meta = env.tab(agent, asleep=GONE)
    input_ready.forget(meta.id)
    assert run(agent_messages._reopen_in_shell(meta.id)) is bool(typed)
    assert [text for text in keys if text] == typed
