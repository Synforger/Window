"""A patrol that types a message to carry on moves a tab to the account it is to be reopened on before it claims the tab
(`error_resume/carry_on_move.py`), for the limit resume, the error resume and the login resume, and for the account hold's
resume of a stopped tab (`account_hold/hold_resume.py`). The move is the real one, with the records in one folder or in two;
the stop and the start of the tab's claude, what is read of the process table, the usage log and the typing are replaced.
The typing moves the tab the way a wake does, so a patrol that held the tab's claim while it typed would get nothing
typed."""
from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

import backend._common.config as config
import backend.account_fallback.fallback_patrol as fallback_patrol
import backend.account_hold.hold_continue as hold_continue
import backend.account_hold.hold_mail as hold_mail
import backend.account_hold.hold_resume as hold_resume
import backend.account_hold.new_conversation_account as unstarted
import backend.accounts.tab_restart as tab_restart
import backend.error_resume.carry_on_move as carry_on_move
import backend.error_resume.error_patrol as error_patrol
import backend.error_resume.error_sensors as error_sensors
import backend.error_resume.login_patrol as login_patrol
import backend.error_resume.login_sensors as login_sensors
import backend.fork.lineage as lineage
import backend.jsonl.jsonl_watcher as jsonl_watcher
import backend.limit_resume.resume_patrol as resume_patrol
import backend.terminal.routes as pty_routes
import backend.terminal.runner as pty_runner
from backend._common import state as state_mod
from backend._common.lost_mark import LostMark
from backend._common.state import SleepMark, sessions_meta
from backend.account_fallback.fallback_sensors import TabBreak
from backend.account_fallback.fallback_settings import WEEKDAYS
from backend.child_watch.child_memo import DONE
from backend.error_resume.login_judgement import FolderLogin
from backend.terminal.pty_discover import ClaudeLook
from backend.terminal.receipt import Stage
from backend.tests.account_fallback.conftest import usage_row
from backend.tests.async_run import run
from backend.tests.error_resume.samples import error_row
from backend.tests.limit_samples import iso, lines_of, message_row, stopped_mid_turn, use_accounts

CWD = "/work/cwd"
CLAUDE_ID = "OLD"
CLAUDE_PID = 4242
AHEAD_PCT = 5


class Stopped(BaseException):
    """The backend is stopped here: nothing after it runs."""


def _rows_of(kind: str, now: float) -> list[dict]:
    """A conversation that ends in the stop the patrol of `kind` answers."""
    if kind == "limit":
        return stopped_mid_turn(iso(now - 600))
    error = "server_error" if kind == "error" else "authentication_failed"
    stop = {**error_row("e1", now - 120, error=error), "parentUuid": "u1", "sessionId": CLAUDE_ID}
    return [message_row("u1", None, "user", "go", iso(now - 300)), stop]


def _account_rows(env) -> list[dict]:
    work = {"over": 96, "ahead": 100 - AHEAD_PCT - 3}.get(env.where, 10)
    personal = 96 if env.where == "pushed-back" else 10
    return [usage_row(account, five=pct, five_resets=env.now + 3600, ts=env.now - 5)
            for account, pct in (("work", work), ("personal", personal))]


@pytest.fixture(params=[False, True], ids=["own-folders", "one-folder"])
def env(request, tmp_path, monkeypatch, isolated_state):
    """`env.tab(kind, where)` makes a sleeping tab whose conversation ends in the stop of `kind` (`limit`, `error`,
    `login`). `where`: `over` = it runs on `work`, which is at its line; `ahead` = near its line, so a wake moves it
    ahead; `back` = it runs on `personal` for `work`, which is clear again; `pushed-back` = the same, with `personal` at
    its own line; `stay` = no move is needed. `env.sent` holds (account, text) of what reached a tab, which its record
    holds too, and `env.stage` how the typing goes."""
    one_folder = request.param
    home = tmp_path / "home"
    projects = home / ".claude" / "projects"
    folder = projects / config.cwd_to_project_dirname(CWD)
    folder.mkdir(parents=True)
    work_projects = tmp_path / "work" / "projects"
    work_projects.parent.mkdir()
    if one_folder:
        work_projects.symlink_to(projects)
    else:
        work_projects.mkdir()
    monkeypatch.setenv("HOME", str(home))
    use_accounts(monkeypatch, {
        "personal": {"display_name": "Personal", "env": {},
                     "hold": {"seven_day_at_pct": {day: 90 for day in WEEKDAYS}, "five_hour_at_pct": 90}},
        "work": {"display_name": "Work", "env": {"CLAUDE_CONFIG_DIR": str(tmp_path / "work")},
                 "fallback": {"to": "personal", "at_pct": 95, "ahead_pct": AHEAD_PCT}}})
    monkeypatch.setattr(config, "CLAUDE_PROJECTS_DIRS", [projects, work_projects], raising=False)
    agent_id = next(iter(config.AGENTS))
    monkeypatch.setattr(config, "AGENTS", {agent_id: {"cwd": CWD}})

    env = SimpleNamespace(now=time.time(), where="stay", sent=[], stage=Stage.DELIVERED, events=[], at_stop=None,
                          at_spawn=None, stopped_ok=True, claude=True, one_folder=one_folder, record=None)

    def record_of(session_id: str):
        meta = sessions_meta[session_id]
        if meta.resume_session_id:
            found = [path for root in (projects, work_projects) for path in root.glob(f"*/{meta.resume_session_id}.jsonl")]
            if found:
                return found[0]
        return env.record

    def make(kind: str, where: str, **fields):
        env.where = where
        tab = isolated_state.register_session(agent_id, title="Tab", **fields)
        folder_of_account = folder
        if where in ("back", "pushed-back"):
            tab.account_id, tab.fallback_from = "personal", "work"
        else:
            tab.account_id = "work"
            if not one_folder:
                folder_of_account = work_projects / config.cwd_to_project_dirname(CWD)
                folder_of_account.mkdir(exist_ok=True)
        env.record = folder_of_account / f"{CLAUDE_ID}.jsonl"
        env.record.write_text("\n".join(lines_of(_rows_of(kind, env.now))) + "\n", encoding="utf-8")
        tab.sleep = SleepMark(claude_sid=CLAUDE_ID, record=str(env.record), slept_at=int(env.now - 60),
                              account_id=tab.account_id)
        state_mod.save_sessions_meta()
        return tab
    env.tab = make

    monkeypatch.setattr(pty_runner, "jsonl_path_for_session", record_of)
    monkeypatch.setattr(jsonl_watcher, "get_jsonl_for", record_of)

    async def stop_claude(session_id):
        env.events.append("stop")
        if env.at_stop is not None:
            env.at_stop()
        return env.stopped_ok

    async def spawn(session_id, **_kwargs):
        env.events.append("start")
        if env.at_spawn is not None:
            env.at_spawn()
    monkeypatch.setattr(tab_restart, "stop_tab", stop_claude)
    monkeypatch.setattr(pty_routes, "ensure_pty_session_for", spawn)
    monkeypatch.setattr(tab_restart.session_history, "record_end", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(tab_restart.jsonl_watcher, "unregister", lambda _sid: None)
    monkeypatch.setattr(lineage, "carry_over", lambda *_args: None)

    for module in (fallback_patrol, hold_mail, hold_continue, resume_patrol, error_patrol, error_sensors, login_sensors):
        if hasattr(module, "read_all_rate_limits_tail"):
            monkeypatch.setattr(module, "read_all_rate_limits_tail", lambda: _account_rows(env))
    pid = lambda _sid: CLAUDE_PID if env.claude else None  # noqa: E731
    monkeypatch.setattr(resume_patrol, "claude_pid_in_pane", pid)
    monkeypatch.setattr(resume_patrol, "_found_due", {})
    monkeypatch.setattr(resume_patrol, "_seen_at_limit", {})
    for module in (error_sensors, login_sensors):
        monkeypatch.setattr(module, "look_for_claude", lambda _sid: ClaudeLook(pid(_sid)))
        monkeypatch.setattr(module, "read_tab_break", lambda _sid: TabBreak(None, ()))
        monkeypatch.setattr(module, "takes_asks", lambda _sid: False)
    monkeypatch.setattr(login_sensors, "read_input_box", lambda _sid: "")
    monkeypatch.setattr(login_patrol, "_not_typed", set())
    monkeypatch.setattr(hold_resume, "read_tab_break", lambda _sid: TabBreak(None, ()))
    monkeypatch.setattr(unstarted, "has_no_claude", lambda sid: sessions_meta[sid].sleep is None and not env.claude)
    monkeypatch.setattr(unstarted, "is_shell_with_conversation",
                        lambda sid: sessions_meta[sid].sleep is None and not env.claude)

    async def signed_in(_account, _now):
        return FolderLogin(logged_in=True, expires_at=env.now + 86400)
    monkeypatch.setattr(login_patrol, "login_of", signed_in)

    async def type_into(session_id, text, **_kwargs):
        if not await unstarted.move_before_reopen(session_id):
            return Stage.NOT_TYPED                       # a wake refuses a tab it could not move
        meta = sessions_meta[session_id]
        meta.sleep, meta.launch_owed = None, False
        if env.stage.counts_as_sent:
            env.sent.append((meta.account_id, text))
            _record(record_of(session_id), text)
        return env.stage
    for module in (resume_patrol, error_patrol, login_patrol, hold_continue):
        monkeypatch.setattr(module, "send_to_tab", type_into)
    return env


def _record(path, text: str) -> None:
    """The row the claude writes for a message typed into it."""
    last = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])["uuid"]
    row = {**message_row(f"typed-{time.time_ns()}", last, "user", text, iso(time.time())), "origin": {"kind": "human"}}
    with path.open("a", encoding="utf-8") as record:
        record.write(json.dumps(row) + "\n")


PATROLS = {"limit": resume_patrol.tick, "error": error_patrol.tick, "login": login_patrol.tick}
MARKS = {"limit": "limit_resumed", "error": "error_resumed", "login": "login_resumed"}


def _look(env, kind: str) -> None:
    if kind == "limit":            # the stop was seen at the line: a row after it under the line ends it
        for session_id in sessions_meta:
            resume_patrol._seen_at_limit[session_id] = "lim1"
    run(PATROLS[kind]())


def _carry_on_owed(env) -> None:
    run(hold_resume.carry_on_owed(_account_rows(env), {}, env.now))


def _restart() -> None:
    """What a restart of the backend reads back."""
    loaded = state_mod._load_sessions_meta()
    sessions_meta.clear()
    sessions_meta.update(loaded)


# The limit resume answers no stop while the tab's account is at its line, so what takes it to the fallback account is a
# move ahead of the line. The login resume types on no account a line sends a tab to, only back to the one it belongs to.
MOVES = [("limit", "ahead", "personal"), ("limit", "back", "work"),
         ("error", "over", "personal"), ("error", "back", "work"), ("error", "pushed-back", "work"),
         ("login", "back", "work"), ("login", "pushed-back", "work")]


@pytest.mark.parametrize(("kind", "where", "target"), MOVES)
def test_a_tab_to_be_woken_on_another_account_is_moved_and_told_once(env, kind, where, target):
    tab = env.tab(kind, where)
    _look(env, kind)
    assert [account for account, _text in env.sent] == [target]
    assert (tab.account_id, tab.owes_carry_on) == (target, False)
    assert getattr(tab, MARKS[kind]) is not None
    _look(env, kind)
    _carry_on_owed(env)
    assert len(env.sent) == 1 and env.events == ["stop", "start"]


@pytest.mark.parametrize("kind", PATROLS)
def test_a_tab_that_needs_no_move_is_told_as_before_and_owes_nothing(env, kind):
    tab = env.tab(kind, "stay")
    _look(env, kind)
    assert [account for account, _text in env.sent] == ["work"]
    assert env.events == [] and not tab.owes_carry_on


@pytest.mark.parametrize("kind", PATROLS)
def test_a_tab_that_could_not_be_moved_is_left_as_it_was_and_told_at_a_later_look(env, kind):
    tab = env.tab(kind, "back")
    env.stopped_ok = False
    _look(env, kind)
    assert env.sent == [] and (tab.account_id, tab.owes_carry_on) == ("personal", False)
    assert getattr(tab, MARKS[kind]) is None and tab.sleep is not None
    env.stopped_ok = True
    _look(env, kind)
    assert [account for account, _text in env.sent] == ["work"]


@pytest.mark.parametrize("kind", PATROLS)
def test_a_tab_moved_but_not_opened_owes_the_message(env, kind):
    tab = env.tab(kind, "back")

    def fail():
        raise RuntimeError("no terminal")
    env.at_spawn = fail
    _look(env, kind)
    assert env.sent == [] and (tab.account_id, tab.owes_carry_on, tab.launch_owed) == ("work", True, True)
    assert tab.sleep is None and getattr(tab, MARKS[kind]) is None
    _carry_on_owed(env)                                     # opened since (`owed_launches`), at a break
    _look(env, kind)
    assert [account for account, _text in env.sent] == ["work"]


@pytest.mark.parametrize("kind", PATROLS)
def test_a_tab_whose_claude_is_still_starting_is_told_without_reading_it(env, kind):
    env.tab(kind, "back")
    env.claude = False                                      # not seen yet: the typing waits for the launch
    _look(env, kind)
    assert [account for account, _text in env.sent] == ["work"]


@pytest.mark.parametrize("stage", [Stage.NOT_TYPED, Stage.GATED])
@pytest.mark.parametrize("kind", PATROLS)
def test_a_message_not_typed_after_the_move_is_the_account_holds(env, kind, stage):
    tab = env.tab(kind, "back")
    env.stage = stage
    _look(env, kind)
    assert env.sent == [] and tab.owes_carry_on and getattr(tab, MARKS[kind]) is not None
    env.stage = Stage.DELIVERED
    _look(env, kind)
    assert env.sent == []                                   # the patrol does not type it again
    _carry_on_owed(env)
    _look(env, kind)
    assert len(env.sent) == 1 and not tab.owes_carry_on


def _stopped_at_a_line(meta):
    meta.held_at = time.time()


def _cut_off(meta):
    meta.lost = LostMark(claude_sid="s", stop="x", stopped_at=1.0, found_at=2.0)


def _paid(meta):
    meta.owes_carry_on = False


@pytest.mark.parametrize("meanwhile", [_stopped_at_a_line, _cut_off, _paid])
@pytest.mark.parametrize("kind", PATROLS)
def test_nothing_is_typed_when_something_else_took_the_tab_up_after_the_move(env, kind, meanwhile):
    tab = env.tab(kind, "back")
    env.at_spawn = lambda: meanwhile(tab)
    _look(env, kind)
    assert env.sent == [] and getattr(tab, MARKS[kind]) is None


@pytest.mark.parametrize("kind", PATROLS)
def test_a_child_that_reported_after_the_move_is_not_told_and_owes_nothing(env, kind, monkeypatch):
    parent = env.tab(kind, "back")
    tab = env.tab(kind, "back", child=True, parent_id=parent.id)
    sessions_meta.pop(parent.id)
    monkeypatch.setattr(carry_on_move, "memo_state", lambda _memo: DONE)
    _look(env, kind)
    assert env.sent == [] and not tab.owes_carry_on


@pytest.mark.parametrize("kind", PATROLS)
@pytest.mark.parametrize("moment", ["before the move is saved", "after the move is saved", "after the typing"])
def test_a_backend_stopped_on_the_way_gets_one_message_to_the_tab(env, kind, moment, monkeypatch):
    tab_id = env.tab(kind, "back").id

    def stop():
        raise Stopped
    if moment == "before the move is saved":
        env.at_stop = stop
    elif moment == "after the move is saved":
        env.at_spawn = stop
    else:
        for module in (resume_patrol, error_patrol, login_patrol):
            typed = module.send_to_tab

            async def type_then_stop(session_id, text, typed=typed):
                await typed(session_id, text)
                raise Stopped
            monkeypatch.setattr(module, "send_to_tab", type_then_stop)
    with pytest.raises(Stopped):
        _look(env, kind)
    env.at_stop = env.at_spawn = None
    _restart()
    for module in (resume_patrol, error_patrol, login_patrol):
        monkeypatch.setattr(module, "send_to_tab", hold_continue.send_to_tab)
    _look(env, kind)
    _carry_on_owed(env)
    _look(env, kind)
    assert len(env.sent) == 1 and not sessions_meta[tab_id].owes_carry_on


@pytest.mark.parametrize("kind", ["error", "login"])
def test_a_tab_with_no_claude_is_left_to_the_error_resume_and_moved_by_the_login_resume(env, kind):
    tab = env.tab(kind, "back")
    tab.sleep = None
    env.claude = False
    _look(env, kind)
    if kind == "error":
        assert env.sent == [] and env.events == []          # the lost resume's (`lost_resume/`)
    else:
        assert [account for account, _text in env.sent] == ["work"] and env.events == ["stop", "start"]


def test_the_limit_resume_leaves_a_running_tab_that_is_owed_a_message(env):
    tab = env.tab("limit", "stay")
    tab.sleep, tab.owes_carry_on = None, True
    _look(env, "limit")
    _look(env, "limit")
    assert env.sent == []


def _held(env):
    tab = env.tab("limit", "back")
    tab.held_at, tab.owes_carry_on = env.now - 60, True
    state_mod.save_sessions_meta()
    return tab


def _resume_stopped(env) -> None:
    run(hold_resume.resume_on_home(_account_rows(env), {}, env.now))


def test_a_stopped_tab_moved_to_be_resumed_is_told_once(env):
    tab = _held(env)
    _resume_stopped(env)
    assert [account for account, _text in env.sent] == ["work"]
    assert (tab.held_at, tab.owes_carry_on) == (None, False)


@pytest.mark.parametrize("trouble", ["not opened", "not typed"])
def test_a_stopped_tab_moved_and_not_told_keeps_its_message_for_the_next_look(env, trouble):
    tab = _held(env)
    if trouble == "not opened":
        def fail():
            raise RuntimeError("no terminal")
        env.at_spawn = fail
    else:
        env.stage = Stage.NOT_TYPED
    _resume_stopped(env)
    assert env.sent == [] and (tab.held_at, tab.owes_carry_on) == (None, True)
    env.stage = Stage.DELIVERED
    _carry_on_owed(env)
    assert [account for account, _text in env.sent] == ["work"] and not tab.owes_carry_on


def test_a_move_that_carries_nothing_on_leaves_the_stop_and_takes_the_sleep_mark_off(env):
    tab = _held(env)
    run(fallback_patrol.move_before_wake(tab.id))
    assert (tab.account_id, tab.sleep) == ("work", None)
    assert tab.held_at is not None
