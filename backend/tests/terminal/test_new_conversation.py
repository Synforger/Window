"""A tab whose next conversation was asked to be a new one (the restart, the rollover) keeps that in its saved
definition: after a restart of the backend the conversation left behind is not reopened, and the words a rollover opens
the next one with are not lost."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.jsonl.jsonl_predicates import ROLLOVER_OPENING

# The backend's modules that read the settings are read inside the fixtures, under the test settings.

LAUNCHER = {"launch_alias": "agent_a", "launcher": True, "cwd": "/work"}
OPENING = f'{ROLLOVER_OPENING}\n<session-rollover phase="start">\ntier=normal\nhandover words\n</session-rollover>'
OLD = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def env(monkeypatch, tmp_path, isolated_state, agent_folder):
    """One launcher tab with a bound conversation, a pane that holds a shell, and a `restart_backend` that forgets
    everything memory holds and reads the saved files again."""
    import backend.account_hold.new_conversation_account as account_choice
    import backend.accounts.tab_restart as tab_restart
    import backend.jsonl.jsonl_watcher as jsonl_watcher
    import backend.jsonl.routes as jsonl_routes
    import backend.routes.rollover as rollover_routes
    import backend.routes.sessions as sessions_routes
    import backend.terminal.first_message as first_message
    import backend.terminal.input_ready as input_ready
    import backend.terminal.new_conversation as marks
    import backend.terminal.routes as pty_routes
    import backend.terminal.session_resolver as session_resolver

    state = isolated_state
    monkeypatch.setattr(session_resolver, "resolve_agent_cfg", lambda _sid: dict(LAUNCHER))
    monkeypatch.setattr(jsonl_watcher, "_PERSIST_PATH", tmp_path / "bindings.json")
    monkeypatch.setattr(jsonl_watcher, "_bindings", {})
    monkeypatch.setattr(jsonl_watcher, "_confirmed_paths", {})

    keys: list[str] = []
    held: list[str] = []
    openings: list[str] = []

    async def nothing(_sid, **_kwargs):
        return None

    async def typeable(_sid, _timeout):
        return True

    def send_keys(_sid, text=None, key=None, enter=False):
        if text is not None:
            keys.append(text)
            if "--first-message-file " in text:
                openings.append(Path(text.split("--first-message-file ", 1)[1].strip("'")).read_text(encoding="utf-8"))
        return True

    def hold(_sid, item):
        held.append(item.text)
        return item.hold_id

    monkeypatch.setattr(first_message, "claude_in_pane", lambda _sid: False)
    monkeypatch.setattr(first_message, "ensure_pty_session_for", nothing)
    monkeypatch.setattr(first_message, "register_claude_when_ready", nothing)
    monkeypatch.setattr(first_message, "tmux_send_keys", send_keys)
    monkeypatch.setattr(first_message, "wait_until_typeable", typeable)
    monkeypatch.setattr(first_message, "_uploads_dir", lambda: tmp_path / "uploads")
    monkeypatch.setattr(first_message, "_hold", hold)
    monkeypatch.setattr(first_message, "_carried", {})

    async def stopped(_sid):
        return True

    monkeypatch.setattr(tab_restart, "stop_tab", stopped)
    monkeypatch.setattr(pty_routes, "ensure_pty_session_for", nothing)
    monkeypatch.setattr(jsonl_routes, "request_sid_tail_reset", lambda _sid: None)
    monkeypatch.setattr(account_choice, "choose_account_for_new_conversation", lambda _sid: None)
    monkeypatch.setattr(rollover_routes, "ROLL_DELAY_SEC", 0)
    monkeypatch.setattr(rollover_routes, "operator_last", lambda _sid, _record: [])
    monkeypatch.setattr(rollover_routes, "jsonl_path_for_session", lambda _sid: None)

    tab = state.register_session("agent_a", title="A")
    record = tmp_path / f"{OLD}.jsonl"
    record.write_text("{}\n", encoding="utf-8")
    jsonl_watcher.confirm_bind(tab.id, OLD, str(record))
    input_ready.forget(tab.id)

    def restart_backend() -> None:
        state.save_sessions_meta()
        state.sessions_meta.clear()
        state.sessions_meta.update(state._load_sessions_meta())
        input_ready.forget(tab.id)
        jsonl_watcher._bindings.clear()
        jsonl_watcher._confirmed_paths.clear()
        jsonl_watcher._load_bindings()

    def launch(text: str):
        return asyncio.run(first_message.launch_with_first_message(tab.id, text))

    yield SimpleNamespace(state=state, tab=tab.id, keys=keys, held=held, openings=openings, record=record,
                          restart_backend=restart_backend, launch=launch, stop_module=tab_restart,
                          sessions=sessions_routes, rollover=rollover_routes, resolver=session_resolver,
                          first_message=first_message, input_ready=input_ready, watcher=jsonl_watcher, marks=marks)
    input_ready.forget(tab.id)


def _restart_tab(env) -> dict:
    return asyncio.run(env.sessions.restart_session(env.tab))


def _roll_until_the_backend_goes_down(env, monkeypatch) -> None:
    """A rollover whose old claude ends and whose backend goes down before the next conversation's opening is typed."""
    async def gone(*_args, **_kwargs):
        raise asyncio.CancelledError

    with monkeypatch.context() as patch:
        patch.setattr(env.rollover, "pty_send", gone)
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(env.rollover._roll(env.tab, lambda _said: OPENING))


def test_a_restarted_tab_starts_anew_after_the_backend_starts_again(env):
    assert _restart_tab(env)["ok"] is True
    env.restart_backend()
    assert env.resolver.resume_command_for(env.tab) is None
    assert env.launch("hello") == {"ok": True, "launched": True}
    assert env.openings == ["hello"]


def test_a_backend_that_goes_down_while_the_old_claude_is_stopped_does_not_reopen_it(env, monkeypatch):
    async def gone(_sid):
        raise asyncio.CancelledError            # the claude may be gone, its binding is still saved

    with monkeypatch.context() as patch:
        patch.setattr(env.stop_module, "stop_tab", gone)
        with pytest.raises(asyncio.CancelledError):
            _restart_tab(env)
    env.restart_backend()
    assert env.resolver.resume_command_for(env.tab) is None
    assert env.resolver.resolve_launch_alias(env.tab) is None
    assert env.launch("hello") == {"ok": True, "launched": True}
    assert env.openings == ["hello"]


def test_a_sleeping_tab_that_is_restarted_does_not_come_back_to_the_conversation_it_slept_in(env):
    from backend._common.state import SleepMark
    env.state.sessions_meta[env.tab].sleep = SleepMark(claude_sid=OLD, record=str(env.record), slept_at=1,
                                                       account_id=None)
    assert _restart_tab(env)["ok"] is True
    assert env.launch("hello") == {"ok": True, "launched": True}
    assert env.openings == ["hello"] and not any("--resume" in line for line in env.keys)


def test_the_opening_of_a_rollover_outlives_the_backend(env, monkeypatch):
    _roll_until_the_backend_goes_down(env, monkeypatch)
    env.restart_backend()
    out = env.launch("operator's words")
    assert out["ok"] and out["launched"] and out["hold_id"]
    assert env.openings == [OPENING]                    # one conversation, opened with the handover
    assert env.held == ["operator's words"]             # and the operator's words follow it


def test_a_restarted_tab_whose_claude_cannot_be_stopped_keeps_what_it_had(env, monkeypatch):
    async def refused(_sid):
        return False

    monkeypatch.setattr(env.stop_module, "stop_tab", refused)
    assert _restart_tab(env) == {"ok": False, "reason": "tab_not_stopped"}
    assert env.state.sessions_meta[env.tab].new_conversation is None
    assert env.resolver.resume_command_for(env.tab) == f"agent_a --resume {OLD}"


def test_the_mark_goes_when_the_next_claude_is_heard_from_and_not_while_the_old_one_is_ended(env, monkeypatch):
    seen: list[object] = []

    async def heard_while_ending(sid):
        env.marks.note_claude_heard(sid)            # the old claude's last words
        seen.append(env.state.sessions_meta[sid].new_conversation)
        return True

    monkeypatch.setattr(env.stop_module, "stop_tab", heard_while_ending)
    _restart_tab(env)
    assert seen[0] is not None and env.state.sessions_meta[env.tab].new_conversation is not None
    env.marks.note_claude_heard(env.tab)
    assert env.state.sessions_meta[env.tab].new_conversation is None


@pytest.mark.parametrize("event, payload", [("SessionStart", {"source": "startup"}), ("UserPromptSubmit", {"prompt": "x"})])
def test_the_hooks_of_the_next_claude_take_the_mark_off(env, monkeypatch, event, payload):
    import backend.routes.hooks as hooks
    heard: list[str] = []
    monkeypatch.setattr(hooks, "note_claude_heard", heard.append)
    context = hooks.HookContext(payload=payload, event=event, claude_sid="new", cwd=None, pwa_sid_hdr=env.tab,
                                transcript="/nowhere/new.jsonl", bound_path=None, pwa_session_id=env.tab)
    asyncio.run(hooks.HOOK_HANDLERS[event].handler(context))
    assert heard == [env.tab]


def test_a_rollover_types_its_opening_once(env):
    asyncio.run(env.rollover._roll(env.tab, lambda _said: OPENING))
    assert env.openings == [OPENING] and env.held == []
    # asked for again while that launch is in flight (the patrol, a late rollover): not typed, not kept
    assert asyncio.run(env.marks.start_owed_conversation(env.tab)) is False
    assert env.first_message.hold_while_launching(env.tab, OPENING) == {"ok": True, "launched": True}
    assert env.openings == [OPENING] and env.held == []


def test_a_rollover_does_not_type_again_what_an_earlier_message_already_started(env, monkeypatch):
    typed: list[str] = []

    async def started_meanwhile(_sid, **_kwargs):
        env.marks.note_claude_heard(env.tab)        # a launch carried the opening and its claude is up
        return {"ok": True}

    async def type_in(_sid, payload, _key=None, **_):
        typed.append(payload["text"])
        return {"ok": True}

    monkeypatch.setattr(env.sessions, "restart_tab", started_meanwhile)
    monkeypatch.setattr(env.rollover, "pty_send", type_in)
    asyncio.run(env.rollover._roll(env.tab, lambda _said: OPENING))
    assert typed == []


def test_the_patrol_starts_the_owed_conversation_after_the_backend_starts_again(env, monkeypatch):
    _roll_until_the_backend_goes_down(env, monkeypatch)
    env.restart_backend()
    monkeypatch.setattr(env.marks, "claude_in_pane", lambda _sid: False)
    meta = env.state.sessions_meta[env.tab]
    assert env.marks.owed_first_message(meta)
    assert asyncio.run(env.marks.start_owed_conversation(env.tab)) is True
    assert asyncio.run(env.marks.start_owed_conversation(env.tab)) is False      # its launch is in flight
    assert env.openings == [OPENING]


@pytest.mark.parametrize("blocker", ["claude runs", "tmux gives no answer", "a restart only", "no tab"])
def test_nothing_is_started_for_a_tab_that_is_owed_nothing_or_has_a_claude(env, monkeypatch, blocker):
    monkeypatch.setattr(env.marks, "claude_in_pane",
                        lambda _sid: None if blocker == "tmux gives no answer" else blocker == "claude runs")
    tab = env.tab
    if blocker == "a restart only":
        _restart_tab(env)
    elif blocker != "no tab":
        from backend._common.new_conversation_mark import NewConversationMark
        env.state.sessions_meta[tab].new_conversation = NewConversationMark(OPENING)
    else:
        tab = "ses_gone"
    assert asyncio.run(env.marks.start_owed_conversation(tab)) is False
    assert env.openings == []


def test_an_account_move_of_a_restarted_tab_carries_no_conversation(env, monkeypatch):
    import backend.accounts.account_move as account_move
    from backend._common.new_conversation_mark import NewConversationMark
    monkeypatch.setattr(account_move.jsonl_resolver, "resolve_jsonl", lambda _sid, **_: None)
    meta = env.state.sessions_meta[env.tab]
    assert not account_move.holds_no_conversation(env.tab, meta)
    meta.new_conversation = NewConversationMark()
    assert account_move.holds_no_conversation(env.tab, meta)


def test_the_words_owed_are_on_disk_and_in_no_list_or_log(env, monkeypatch, caplog):
    caplog.set_level("DEBUG")
    _roll_until_the_backend_goes_down(env, monkeypatch)
    env.restart_backend()
    env.launch("go")
    from backend.tier_close.tab_closer import records_of
    for shown in (env.sessions.session_row(env.state.sessions_meta[env.tab]), *records_of([env.tab])):
        assert "new_conversation" not in shown
    assert "handover words" not in caplog.text


@pytest.mark.parametrize("stored, mark_text", [
    ({"first_message": "words"}, "words"), ({"first_message": None}, None), ({"first_message": 3}, None),
])
def test_a_stored_mark_is_read_back(stored, mark_text):
    from backend._common.new_conversation_mark import NewConversationMark
    assert NewConversationMark.from_dict(stored) == NewConversationMark(mark_text)
    assert NewConversationMark.from_dict(None) is None and NewConversationMark.from_dict("x") is None


def test_words_given_up_on_still_open_the_conversation_the_next_message_starts(env, monkeypatch):
    _roll_until_the_backend_goes_down(env, monkeypatch)
    env.restart_backend()
    meta = env.state.sessions_meta[env.tab]
    meta.new_conversation = replace(meta.new_conversation, tries=3, first_tried_at=1.0, tried_at=2.0, gave_up=True)
    env.state.save_sessions_meta()
    env.restart_backend()
    assert env.state.sessions_meta[env.tab].new_conversation.gave_up
    env.launch("go")
    assert env.openings == [OPENING] and env.held == ["go"]
