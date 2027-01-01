"""A tab whose conversation record is gone is opened with a new conversation, not with a `claude --resume` that ends at
once; a record that exists anywhere, and one that cannot be told, is resumed as before. One that exists only under another
folder of the same records (= the agent's working folder was renamed) is first brought where Claude Code looks.

No tmux and no claude: the look at the terminal and its start are replaced, and what would be typed into the new shell is
kept.
"""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import backend._common.config as config
from backend._common.new_conversation_mark import NewConversationMark
from backend._common.state import SleepMark
from backend.jsonl import chain, history, jsonl_watcher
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


def record_under_old_name(env, *, folder: str = "-old-name", text: str = "the conversation\n") -> Path:
    """A record of the conversation `GONE` left under the name the agent's working folder had before."""
    record = env.personal / folder / f"{GONE}.jsonl"
    record.parent.mkdir()
    record.write_text(text)
    return record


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


@pytest.mark.parametrize("agent", ["plain", "launched"])
@pytest.mark.parametrize("named", ["asleep", "resume"])
def test_a_record_under_the_folder_s_old_name_is_opened_from_the_folder_claude_looks_in(env, named, agent):
    """The agent's working folder was renamed: Claude Code looks for a conversation in the folder of the new name."""
    old = record_under_old_name(env)
    meta = env.tab(agent, **{named: GONE})
    assert opened(env, meta) in (f"claude --resume {GONE}", f"launch --resume {GONE}")
    assert [path.name for path in (env.personal / "-cwd").iterdir()] == [old.name]
    assert (env.personal / "-cwd" / old.name).samefile(old) and old.read_text() == "the conversation\n"


def test_a_tab_known_only_by_its_binding_is_opened_from_the_folder_claude_looks_in(env, monkeypatch):
    """After a restart of the machine: the tab neither sleeps nor was to reopen anything."""
    old = record_under_old_name(env)
    meta = env.tab("plain")
    monkeypatch.setattr(jsonl_watcher, "list_bindings",
                        lambda: {meta.id: {"confirmed": True, "jsonl_path": str(old)}})
    assert opened(env, meta) == f"claude --resume {GONE}"
    assert (env.personal / "-cwd" / old.name).samefile(old)


def test_a_record_brought_under_the_new_name_stays_one_conversation_of_the_screen(env):
    """The tab ends the conversation under the old name, goes on under the new one and then starts another."""
    old = record_under_old_name(env)
    meta = env.tab("plain", asleep=GONE)
    opened(env, meta)
    brought = env.personal / "-cwd" / old.name
    history.record_end(meta.id, GONE, str(old))
    assert [segment.path for segment in chain.segments(meta.id, brought)] == [brought]
    with brought.open("a") as record:
        record.write("gone on\n")
    history.record_end(meta.id, GONE, str(brought))
    after = env.personal / "-cwd" / "next.jsonl"
    after.write_text("{}\n")
    ended, current = chain.segments(meta.id, after)
    assert ended.path.read_text() == "the conversation\ngone on\n"
    assert (current.path, current.base) == (after, brought.stat().st_size)


def test_the_newest_record_is_the_one_brought_and_one_in_place_is_left_as_it_is(env):
    old = record_under_old_name(env)
    newer = record_under_old_name(env, folder="-newer-name", text="the conversation, gone on\n")
    os.utime(old, (1, 1))
    brought = env.personal / "-cwd" / old.name
    assert opened(env, env.tab("plain", resume=GONE)) == f"claude --resume {GONE}"
    assert brought.samefile(newer)
    old.write_text("an older one, touched later\n")
    env.typed.clear()
    assert opened(env, env.tab("plain", resume=GONE)) == f"claude --resume {GONE}"
    assert brought.samefile(newer)


def test_a_record_of_an_account_that_keeps_its_own_records_is_not_brought(env):
    (env.work / "-other" / f"{GONE}.jsonl").write_text("{}\n")
    assert opened(env, env.tab("plain", resume=GONE)) == f"claude --resume {GONE}"
    assert list((env.personal / "-cwd").iterdir()) == []


def test_a_tab_asked_for_a_new_conversation_is_brought_no_record(env):
    record_under_old_name(env)
    meta = env.tab("plain", resume=GONE)
    meta.new_conversation = NewConversationMark()
    assert opened(env, meta) == "start-claude"
    assert list((env.personal / "-cwd").iterdir()) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes where the permissions forbid")
def test_a_record_that_cannot_be_brought_does_not_stop_the_opening(env, caplog):
    record_under_old_name(env)
    folder = env.personal / "-cwd"
    folder.chmod(0o500)
    try:
        with caplog.at_level(logging.WARNING):
            assert opened(env, env.tab("plain", resume=GONE)) == f"claude --resume {GONE}"
    finally:
        folder.chmod(0o755)
    assert list(folder.iterdir()) == []
    assert any("could not be brought" in record.getMessage() for record in caplog.records)


def test_a_folder_claude_names_with_a_dash_for_every_sign_is_the_one_looked_in(env, monkeypatch):
    monkeypatch.setitem(config.AGENTS, "plain", {"cwd": "/my_work/日本 v1.2", "launch_alias": "start-claude"})
    old = record_under_old_name(env)
    assert opened(env, env.tab("plain", resume=GONE)) == f"claude --resume {GONE}"
    assert (env.personal / "-my-work----v1-2" / old.name).is_file()


def test_the_folder_claude_is_told_to_keep_its_records_in_is_the_one_looked_in(env, monkeypatch):
    """The agent's own environment names it, and its working folder is a link."""
    records, place = env.tmp / "own" / "projects", env.tmp / "place"
    place.mkdir()
    (env.tmp / "link").symlink_to(place)
    monkeypatch.setitem(config.AGENTS, "plain", {"cwd": str(env.tmp / "link"), "launch_alias": "start-claude",
                                                 "env": {"CLAUDE_CONFIG_DIR": str(env.tmp / "own")}})
    (records / "-old-name").mkdir(parents=True)
    old = records / "-old-name" / f"{GONE}.jsonl"
    old.write_text("the conversation\n")
    assert opened(env, env.tab("plain", resume=GONE)) == f"claude --resume {GONE}"
    assert (records / config.cwd_to_project_dirname(os.path.realpath(place)) / old.name).samefile(old)


def test_a_folder_whose_name_claude_cuts_short_is_left_alone(env, monkeypatch):
    """Claude Code ends such a name with a hash the client cannot make."""
    monkeypatch.setitem(config.AGENTS, "plain", {"cwd": "/" + "a" * 220, "launch_alias": "start-claude"})
    record_under_old_name(env)
    assert opened(env, env.tab("plain", resume=GONE)) == f"claude --resume {GONE}"
    assert sorted(path.name for path in env.personal.iterdir()) == ["-cwd", "-old-name"]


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
