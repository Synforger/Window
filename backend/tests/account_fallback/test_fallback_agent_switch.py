"""The tabs a switch of a whole agent marked are moved at once (`accounts/switch_mover.py`), not at their next break: an
answering one is cut off, keeps the results of its tools and is told once to carry on; a tab with no claude is left to its
reopening or only written; one whose claude does not come up is reported; one another feature holds is taken later; and
the account fallback's patrol leaves a marked tab to the mover.

The switch, the mover and the move are the real ones (the fixture of `conftest.py`); what is read of the tab's terminal and
claude, and the typing of a message, are the test's.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import backend._common.config as config
import backend.account_fallback.fallback_patrol as patrol
import backend.account_fallback.fallback_sensors as sensors
import backend.account_hold.hold_continue as hold_continue
import backend.account_hold.hold_resume as hold_resume
import backend.account_hold.new_conversation_account as unstarted
import backend.accounts.account_move as account_move
import backend.accounts.switch_mover as mover
import backend.jsonl.jsonl_watcher as jsonl_watcher
import backend.jsonl.resolver as jsonl_resolver
import backend.routes.sessions as sessions_route
import backend.terminal.routes as pty_routes
from backend._common.state import sessions_meta
from backend.account_fallback.fallback_sensors import TabBreak
from backend.account_hold import kept_queue
from backend.accounts.agent_switch import switch_tabs
from backend.accounts.tab_claim import claimed
from backend.tests.account_fallback.conftest import env, usage_row  # noqa: F401  (= the fixture of these tests)
from backend.tests.async_run import run
from backend.tests.limit_samples import use_accounts
from backend.terminal.pty_discover import ClaudeLook
from backend.terminal.receipt import Stage
from backend.terminal.stop_result import StopResult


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
        run(_moved(found.to_move, requester=requester, sleeping=found.sleeping))
        return mover.progress()
    env.write, env.switch = write, switch
    return env


async def _moved(session_ids: list[str], **given) -> None:
    mover.start_moves(session_ids, **given)
    await _settled()


async def _settled() -> None:
    while mover._tasks:
        await asyncio.gather(*list(mover._tasks))


def waiting_in_the_queue(env, *texts: str) -> None:
    """The tab's claude is answering with `texts` waiting in its queue, after one text it has read midway."""
    rows = [json.loads(line) for line in env.src.read_text(encoding="utf-8").splitlines() if line.strip()]
    last = next(row for row in reversed(rows) if row.get("type") in ("user", "assistant") and row.get("uuid"))
    added = [
        {"type": "queue-operation", "operation": "enqueue", "content": "already read"},
        {"type": "queue-operation", "operation": "remove", "reason": "absorbed_mid_turn", "content": "already read"},
        {"type": "attachment", "uuid": "queued-read", "parentUuid": last["uuid"],
         "attachment": {"type": "queued_command", "prompt": "already read"}},
        {"type": "assistant", "uuid": "answer-after", "parentUuid": "queued-read",
         "message": {"id": "msg-after", "role": "assistant", "content": [{"type": "text", "text": "read it"}]}},
        *({"type": "queue-operation", "operation": "enqueue", "content": text} for text in texts)]
    with env.src.open("a", encoding="utf-8") as record:
        record.write("".join(json.dumps(row) + "\n" for row in added))


@pytest.fixture
def handed(switched, monkeypatch):
    """`switched`, with the hand-over of the kept messages typed into `switched.typed` too."""
    async def typed(session_id, text, **_given):
        switched.typed.append((session_id, text))
        return Stage.DELIVERED
    monkeypatch.setattr(hold_resume, "send_to_tab", typed)
    monkeypatch.setattr(hold_resume, "no_account_clear", lambda _sid: False)
    return switched


def _texts_typed(env) -> list[str]:
    return ["(carry on)" if 'phase="continue"' in text else text for _sid, text in env.typed]


def test_the_texts_waiting_in_the_queue_are_typed_once_in_order_after_the_message_to_carry_on(handed):
    handed.blocked_by = ("turn_open",)
    waiting_in_the_queue(handed, "first waiting", "second waiting")

    async def scenario():
        await _moved(handed.write("work").to_move)
        while hold_resume._tasks:
            await asyncio.gather(*list(hold_resume._tasks))
    run(scenario())
    assert _texts_typed(handed) == ["(carry on)", "first waiting", "second waiting"]
    assert handed.tab.kept_messages == [] and handed.tab.owes_carry_on is False


def test_the_texts_waiting_in_the_queue_are_on_disk_until_the_message_to_carry_on_has_gone(handed):
    handed.blocked_by = ("turn_open",)
    handed.stuck = {handed.tab.id}                                # its claude does not come up: nothing can be typed
    waiting_in_the_queue(handed, "first waiting", "second waiting")
    handed.switch("work")
    saved = handed.state_module._load_sessions_meta()[handed.tab.id]
    assert saved.kept_messages == ["first waiting", "second waiting"] and saved.owes_carry_on is True
    assert run(hold_resume.deliver_kept(handed.tab.id)) == 0 and handed.typed == []


def test_a_text_carried_over_is_not_given_up_while_nothing_takes_it(handed, monkeypatch):
    async def refused(_session_id, _text, **_given):
        return Stage.NOT_TYPED
    monkeypatch.setattr(hold_resume, "send_to_tab", refused)
    monkeypatch.setattr(hold_resume, "HEAD_KEPT_MAX_SEC", 0.0)
    kept_queue.insert_carried(handed.tab, ["still waiting"], 0, 0.0)
    for _look in range(hold_resume.HEAD_FAILURES_MAX + 1):
        run(hold_resume.deliver_kept(handed.tab.id))
    assert handed.tab.kept_messages == ["still waiting"]


def test_a_move_that_could_not_stop_the_claude_leaves_the_texts_in_its_queue(handed, monkeypatch):
    async def unread(_session_id):
        return StopResult.PANE_UNKNOWN
    monkeypatch.setattr(account_move, "stop_tab_claude", unread)
    handed.blocked_by = ("turn_open",)
    waiting_in_the_queue(handed, "first waiting")
    handed.switch("work")
    assert handed.tab.kept_messages == [] and handed.tab.owes_carry_on is False
    assert handed.tab.account_id == "personal"


def follows_its_record(env, monkeypatch) -> None:
    """The record bound to the tab's claude is the one it was last started on, as it is once the claude announces."""
    real = jsonl_resolver.resolve_jsonl

    def resolve(session_id, *, prefer="live"):
        name = env.tab.resume_session_id
        if prefer == "live" and session_id == env.tab.id and name:
            for folder in (env.work_dir, env.src.parent):
                if (folder / f"{name}.jsonl").is_file():
                    return folder / f"{name}.jsonl"
        return real(session_id, prefer=prefer)
    monkeypatch.setattr(jsonl_resolver, "resolve_jsonl", resolve)


async def _until(test) -> None:
    for _look in range(500):
        if test():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it did not happen")


async def _all_settled() -> None:
    await _settled()
    while hold_resume._tasks:
        await asyncio.gather(*list(hold_resume._tasks))


def test_a_switch_back_while_the_claude_is_coming_up_moves_the_tab_back_and_tells_it_once(handed, monkeypatch):
    follows_its_record(handed, monkeypatch)
    monkeypatch.setattr(mover, "STARTUP_SEC", 5.0)
    handed.blocked_by = ("turn_open",)
    waiting_in_the_queue(handed, "first waiting", "second waiting")
    handed.stuck = {handed.tab.id}                                 # not announced yet

    async def scenario():
        mover.start_moves(handed.write("work").to_move)
        await _until(lambda: f"spawn {handed.tab.id}" in handed.events)
        handed.stuck = set()
        mover.start_moves(handed.write("personal").to_move)
        await asyncio.sleep(0.05)
        sessions_meta[handed.tab.id].launch_owed = False            # the first claude comes up
        await _all_settled()
    run(scenario())
    assert (handed.tab.account_id, handed.tab.fallback_from, handed.tab.moves_now) == ("personal", None, False)
    assert _texts_typed(handed) == ["(carry on)", "first waiting", "second waiting"]
    assert mover.progress() == {"total": 1, "moved": 1, "failed": [], "stuck": [], "done": True}


def test_a_switch_back_while_the_tab_is_being_moved_is_not_lost(handed, monkeypatch):
    follows_its_record(handed, monkeypatch)
    monkeypatch.setattr(mover, "GIVE_UP_SEC", 5.0)
    handed.blocked_by = ("turn_open",)
    waiting_in_the_queue(handed, "first waiting")
    stops, real_stop = [], account_move.stop_tab_claude

    async def scenario():
        gate = asyncio.Event()

        async def slow(session_id):
            stops.append(session_id)
            if len(stops) == 1:
                await gate.wait()
            return await real_stop(session_id)
        monkeypatch.setattr(account_move, "stop_tab_claude", slow)
        mover.start_moves(handed.write("work").to_move)
        await _until(lambda: stops)
        mover.start_moves(handed.write("personal").to_move)       # the first move holds the tab
        await asyncio.sleep(0.05)
        gate.set()
        await _all_settled()
    run(scenario())
    assert (handed.tab.account_id, handed.tab.fallback_from, handed.tab.moves_now) == ("personal", None, False)
    assert _texts_typed(handed) == ["(carry on)", "first waiting"]
    assert len(stops) == 2 and mover.progress()["done"] is True


def test_a_second_switch_adds_to_the_progress_of_one_still_under_way(switched, monkeypatch):
    monkeypatch.setattr(mover, "GIVE_UP_SEC", 5.0)
    other = other_tab(switched)
    switched.write("work")

    async def scenario():
        with claimed(switched.tab.id):
            mover.start_moves([switched.tab.id])
            await asyncio.sleep(0.02)
            mover.start_moves([other.id])
            await _until(lambda: other.account_id == "work" and mover.progress()["moved"] >= 1)
            assert mover.progress() == {"total": 2, "moved": 1, "failed": [], "stuck": [], "done": False}
        await _settled()
    run(scenario())
    assert mover.progress() == {"total": 2, "moved": 2, "failed": [], "stuck": [], "done": True}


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
