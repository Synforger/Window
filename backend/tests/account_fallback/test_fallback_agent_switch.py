"""The tabs a switch of a whole agent marked are moved at once (`accounts/switch_mover.py`), not at their next break: an
answering one is cut off, keeps the results of its tools and is told once to carry on; a tab with no claude is left to its
reopening or only written; one whose claude does not come up is reported; one another feature holds is taken later; and
the account fallback's patrol leaves a marked tab to the mover.

The switch, the mover and the move are the real ones (the fixture of `conftest.py`); what is read of the tab's terminal and
claude, and the typing of a message, are the test's.
"""
from __future__ import annotations

import asyncio

import pytest

import backend._common.config as config
import backend.account_fallback.fallback_patrol as patrol
import backend.account_fallback.fallback_sensors as sensors
import backend.account_hold.hold_continue as hold_continue
import backend.account_hold.new_conversation_account as unstarted
import backend.accounts.account_move as account_move
import backend.accounts.switch_mover as mover
import backend.jsonl.jsonl_watcher as jsonl_watcher
import backend.jsonl.resolver as jsonl_resolver
import backend.routes.sessions as sessions_route
import backend.terminal.routes as pty_routes
from backend._common.state import sessions_meta
from backend.account_fallback.fallback_sensors import TabBreak
from backend.accounts.agent_switch import switch_tabs
from backend.accounts.tab_claim import claimed
from backend.tests.account_fallback.conftest import env, usage_row  # noqa: F401  (= the fixture of these tests)
from backend.tests.async_run import run
from backend.tests.limit_samples import use_accounts
from backend.terminal.pty_discover import ClaudeLook
from backend.terminal.receipt import Stage


@pytest.fixture
def switched(env, monkeypatch):  # noqa: F811
    """`env.tab` on personal with a claude at a break. `env.switch(account)` gives its agent that account, writes it onto
    its tabs and moves them to the end. `env.stuck` names the tabs whose claude does not announce itself; `env.pid` is the
    claude of a tab (None = none); `env.typed` collects the messages to carry on."""
    use_accounts(monkeypatch, {"personal": {"env": {}}, "work": {"env": {"CLAUDE_CONFIG_DIR": "/nonexistent-work"}}})
    monkeypatch.setattr(config, "AGENTS", {env.tab.agent_id: {"cwd": "/work/cwd", "launcher": True}}, raising=False)
    env.tab.account_id, env.tab.fallback_from = "personal", None
    env.pid, env.stuck, env.typed, env.rows = 4242, set(), [], [usage_row(five=10)]
    for name, value in (("RETRY_SEC", 0.01), ("STARTUP_LOOK_SEC", 0.01), ("SLOT_HOLD_SEC", 0.05), ("STARTUP_SEC", 0.1),
                        ("REQUESTER_GRACE_SEC", 0.0), ("GIVE_UP_SEC", 0.3), ("RESUME_DELAY_SEC", 0.0)):
        monkeypatch.setattr(mover, name, value)
    monkeypatch.setattr(mover, "_progress", None)
    monkeypatch.setattr(mover, "_stuck", set())
    monkeypatch.setattr(mover, "look_for_claude", lambda _sid: ClaudeLook(env.pid))
    monkeypatch.setattr(sensors, "read_tab_break", lambda _sid: TabBreak(env.stop, env.blocked_by))
    monkeypatch.setattr(unstarted, "shell_runs_command", lambda _sid: False)

    async def typed(session_id, text):
        env.typed.append((session_id, text))
        return Stage.DELIVERED
    monkeypatch.setattr(hold_continue, "send_to_tab", typed)
    stopped_and_started = pty_routes.ensure_pty_session_for

    async def spawn(session_id, **kwargs):
        await stopped_and_started(session_id, **kwargs)
        if session_id not in env.stuck:
            sessions_meta[session_id].launch_owed = False           # its claude announced itself
    monkeypatch.setattr(pty_routes, "ensure_pty_session_for", spawn)

    def write(account: str):
        merged = {**config.get_config(), "agents": config.AGENTS,
                  "tier_accounts": {"agents": {env.tab.agent_id: {"account": account}}}}

        def get_config() -> dict:
            return merged
        get_config.cache_clear = lambda: None
        monkeypatch.setattr(config, "get_config", get_config)
        return switch_tabs([env.tab.agent_id], account)

    def switch(account: str, *, requester: str | None = None) -> dict:
        found = write(account)
        run(_moved(found.to_move, requester=requester, already_moved=found.asleep))
        return mover.progress()
    env.write, env.switch = write, switch
    return env


async def _moved(session_ids: list[str], **given) -> None:
    mover.start_moves(session_ids, **given)
    await _settled()


async def _settled() -> None:
    while mover._tasks:
        await asyncio.gather(*list(mover._tasks))


def other_tab(env, session_id: str = "ses_other"):
    """Another tab of the agent, on personal, with the conversation of `env.tab`."""
    tab = env.state_module.register_session(env.tab.agent_id, title=session_id, sid=session_id, account_id="personal")
    return tab


@pytest.fixture(autouse=True)
def _state(isolated_state, request):
    if "switched" in request.fixturenames:
        request.getfixturevalue("switched").state_module = isolated_state


def test_a_tab_at_a_break_moves_at_once_and_is_sent_nothing(switched):
    shown = switched.switch("work")
    assert (switched.tab.account_id, switched.tab.fallback_from) == ("work", None)
    assert switched.events == [f"kill {switched.tab.id}", f"spawn {switched.tab.id}"]
    assert switched.typed == [] and switched.tab.account_pinned is False and switched.tab.moves_now is False
    assert shown == {"total": 1, "moved": 1, "failed": [], "stuck": [], "done": True}


@pytest.mark.parametrize("blocked", [("turn_open",), ("processes_running",), ("permission_open",), ("cron_scheduled",)])
def test_a_tab_in_the_middle_of_something_moves_at_once_keeps_its_tools_results_and_is_told_once(switched, blocked):
    switched.blocked_by = blocked
    switched.switch("work")
    assert switched.tab.account_id == "work" and switched.tab.account_pinned is False
    written = (switched.work_dir / f"{switched.tab.resume_session_id}.jsonl").read_text()
    assert "tool_result" in written                                     # the turn under way keeps what its tools gave
    assert [sid for sid, _text in switched.typed] == [switched.tab.id]
    assert 'phase="continue"' in switched.typed[0][1] and switched.tab.owes_carry_on is False


def test_a_claude_that_does_not_come_up_is_named_and_holds_no_other_tab(switched, monkeypatch):
    monkeypatch.setattr(mover, "SLOTS", 1)
    other = other_tab(switched)
    switched.stuck = {switched.tab.id}
    shown = switched.switch("work")
    assert shown["stuck"] == [{"id": switched.tab.id, "title": switched.tab.title}]
    assert (shown["moved"], shown["done"], other.account_id) == (1, True, "work")
    sessions_meta[switched.tab.id].launch_owed = False                  # it came up after all
    assert mover.progress()["stuck"] == [] and mover.progress()["moved"] == 2


def test_a_tab_stopped_at_its_start_is_moved_back_from_the_record_it_names(switched, monkeypatch):
    switched.stuck = {switched.tab.id}
    switched.switch("work")
    # nothing was bound: its claude waits at a window of its own
    monkeypatch.setattr(jsonl_resolver, "resolve_jsonl", lambda _sid, **_given: None)
    switched.stuck = set()
    shown = switched.switch("personal")
    assert (switched.tab.account_id, shown["moved"], shown["failed"], shown["stuck"]) == ("personal", 1, [], [])


def test_the_tab_that_asked_is_moved_last(switched):
    other = other_tab(switched)
    switched.switch("work", requester=switched.tab.id)
    assert switched.events.index(f"spawn {other.id}") < switched.events.index(f"kill {switched.tab.id}")


def test_a_tab_another_feature_holds_is_taken_when_it_is_free_and_still_whole(switched):
    switched.tab.child_account, switched.tab.account_named = "personal", True

    async def scenario():
        with claimed(switched.tab.id) as mine:
            assert mine
            found = switched.write("work")
            mover.start_moves(found.to_move)
            await asyncio.sleep(0.05)
            assert switched.tab.account_id == "personal" and switched.tab.moves_now is True
        await _settled()
    run(scenario())
    assert (switched.tab.account_id, switched.tab.fallback_from, switched.tab.account_named) == ("work", None, False)


def test_a_tab_held_for_too_long_is_left_to_move_at_its_next_break(switched):
    with claimed(switched.tab.id):
        shown = switched.switch("work")
    assert shown["failed"] == [{"id": switched.tab.id, "title": switched.tab.title}] and shown["done"] is True
    assert (switched.tab.moves_now, switched.tab.account_id) == (False, "personal")


def test_a_record_that_cannot_be_read_is_a_failure_not_an_empty_tab(switched, monkeypatch):
    def unreadable(_session_id, **_kwargs):
        raise PermissionError("no")
    monkeypatch.setattr(jsonl_resolver, "resolve_jsonl", unreadable)
    shown = switched.switch("work")
    assert [tab["id"] for tab in shown["failed"]] == [switched.tab.id]
    assert switched.tab.account_id == "personal" and switched.events == []


def test_a_tab_with_no_claude_and_a_conversation_is_left_to_its_reopening(switched):
    switched.pid = None
    shown = switched.switch("work")
    assert (switched.tab.account_id, switched.tab.fallback_from, switched.tab.moves_at_break) == ("personal", "work", True)
    assert switched.events == [] and shown["moved"] == 1 and switched.tab.moves_now is False


@pytest.mark.parametrize("claude", [None, 4242])
def test_a_tab_whose_named_record_is_gone_has_its_terminal_ended_and_its_account_written(switched, claude):
    switched.pid = claude
    switched.src.unlink()
    switched.tab.resume_session_id = "gone"
    jsonl_watcher._confirmed_paths[switched.tab.id] = switched.src      # its claude announced a record never written
    try:
        switched.switch("work")
    finally:
        jsonl_watcher.unregister(switched.tab.id)
    assert (switched.tab.account_id, switched.tab.fallback_from, switched.tab.resume_session_id) == ("work", None, None)
    assert switched.events == [f"kill {switched.tab.id}"]


def test_the_door_of_one_tab_writes_the_account_of_a_tab_whose_record_is_gone(switched):
    switched.src.unlink()
    switched.tab.resume_session_id = "gone"
    out = run(sessions_route.move_session_account(switched.tab.id, {"account_id": "work"}))
    assert (out["account_id"], out["resume_session_id"], out["account_pinned"]) == ("work", None, True)
    assert switched.events == [f"kill {switched.tab.id}"]


def test_the_patrol_leaves_a_marked_tab_to_the_mover(switched):
    switched.write("work")
    assert run(patrol.tick()) == [] and switched.tab.account_id == "personal" and switched.events == []


def test_a_backend_that_starts_again_goes_on_with_the_marked_tabs(switched):
    switched.write("work")
    switched.state_module.save_sessions_meta()
    assert switched.state_module._load_sessions_meta()[switched.tab.id].moves_now is True

    async def scenario():
        mover.resume_moves()
        await _settled()
    run(scenario())
    assert switched.tab.account_id == "work" and switched.tab.moves_now is False


def test_a_switch_the_other_way_before_the_move_leaves_the_tab_where_it_is(switched):
    switched.write("work")
    shown = switched.switch("personal")
    assert (switched.tab.account_id, switched.tab.fallback_from, switched.tab.moves_now) == ("personal", None, False)
    assert switched.events == [] and shown["total"] == 0


def test_a_write_of_the_table_leaves_its_tabs_to_their_break(switched, monkeypatch):
    from backend.accounts import tier_accounts  # noqa: PLC0415
    switched.write("work")
    merged = {**config.get_config(), "tier_accounts": {"agents": {switched.tab.agent_id: {"account": "personal"}}}}
    def get_config() -> dict:
        return merged
    get_config.cache_clear = lambda: None
    monkeypatch.setattr(config, "get_config", get_config)
    switched.tab.account_id, switched.tab.fallback_from = "work", None
    tier_accounts.apply_to_tabs()
    assert (switched.tab.moves_now, switched.tab.moves_at_break) == (False, True)


def test_an_empty_tab_is_only_written(switched, monkeypatch):
    monkeypatch.setattr(account_move, "holds_no_conversation", lambda _sid, _meta: True)
    switched.pid = None
    switched.src.unlink()
    switched.switch("work")
    assert switched.tab.account_id == "work"
