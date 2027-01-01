"""tmux が答えない間と、claude の process が読めない間は、pane の claude が「居ない」ではなく「分からない」になる。起こす・打つ・端末を消す道は何もしない。

tmux の口 (`runner._run_tmux`) だけを差し替える。pane の shell の役はこの試験の process で、その子に `claude` という名の
実プロセスを立てる (= 動いている claude の pane)。
"""
from __future__ import annotations

import contextlib
import os
import subprocess
import time
from types import SimpleNamespace

import psutil
import pytest
from fastapi import HTTPException

import backend.account_hold.new_conversation_account as unstarted
import backend.error_resume.error_sensors as error_sensors
import backend.rollover.rollover as rollover
import backend.sleep.sleep_sensors as sleep_sensors
import backend.terminal.first_message as fm
import backend.terminal.input_ready as input_ready
import backend.terminal.pty_discover as pty_discover
import backend.terminal.runner as runner
import backend.terminal.session_resolver as resolver
import backend.terminal.tab_stop as tab_stop
from backend._common.state import SessionDef
from backend.account_fallback import fallback_judgement, fallback_sensors
from backend.error_resume import error_judgement
from backend.routes import agent_messages as am
from backend.routes import window_hold_wiring
from backend.tests.async_run import run
from backend.terminal.stop_result import StopResult

SID = "ses_unknown"
COMMAND = "main --resume OLD"
# tmux の問いのうち、pane と session の有無を読む物
READS = ("list-panes", "has-session")


class Tmux:
    """`runner._run_tmux` の代わり。`silent` の命令は答えない (= 時間切れ)。ほかは、session が 1 つ在り、その pane の shell が
    この process である tmux として答える。`missing` なら session は無いと答える。"""

    def __init__(self) -> None:
        self.silent: set[str] = set()
        self.silent_times = 0              # `list-panes` が、この回数だけ答えない
        self.missing = False
        self.asked: list[str] = []
        self.keys: list[tuple] = []
        self.killed: list[tuple] = []

    def __call__(self, *args: str, timeout: float = 2.0, text: bool = False):
        command = args[0]
        self.asked.append(command)
        if command in self.silent:
            return None
        if command == "list-panes" and self.silent_times > 0:
            self.silent_times -= 1
            return None
        if command == "send-keys":
            self.keys.append(args)
        if command == "kill-session":
            self.killed.append(args)
        failed = self.missing and command in (*READS, "kill-session")
        out = ""
        if command == "list-panes" and not failed:
            out = f"pwa-{SID}\t{os.getpid()}\n" if "-a" in args else f"{os.getpid()}\n"
        return subprocess.CompletedProcess(args, 1 if failed else 0, stdout=out if text else out.encode(), stderr="")


@pytest.fixture
def tmux(monkeypatch, isolated_state):
    fake = Tmux()
    monkeypatch.setattr(runner, "USE_TMUX_WRAP", True)
    monkeypatch.setattr(runner, "_run_tmux", fake)
    monkeypatch.setattr(pty_discover, "LOOK_AGAIN_SEC", 0, raising=False)
    monkeypatch.setattr(resolver, "_wake_hook", None)
    isolated_state.sessions_meta[SID] = SessionDef(id=SID, agent_id="agent_a", title="tab", created_at=0, child=True)
    input_ready.forget(SID)
    yield fake
    input_ready.forget(SID)


@pytest.fixture
def claude(tmp_path):
    """pane で動いている claude の役。"""
    process = subprocess.Popen(["claude", "60"], executable="/bin/sleep", cwd=tmp_path)
    yield process
    process.kill()
    process.wait(timeout=5)


@pytest.fixture
def opener(monkeypatch, tmux):
    """起こす道の、端末と画面を待つ所を外す。打鍵は差し替えた tmux まで届く。"""
    async def nothing(_sid, **_kw):
        return None

    async def yes(*_args):
        return True

    for module in (fm, am):
        monkeypatch.setattr(module, "ensure_pty_session_for", nothing)
        monkeypatch.setattr(module, "register_claude_when_ready", nothing)
        monkeypatch.setattr(module, "resume_command_for", lambda _sid: COMMAND)
        monkeypatch.setattr(module, "uses_launcher", lambda _sid: True)
    monkeypatch.setattr(fm, "wait_until_typeable", yes)
    monkeypatch.setattr(am, "wait_for_claude_screen", yes)
    monkeypatch.setattr(input_ready, "wait_launched", yes)
    return tmux


def test_a_claude_is_seen_while_tmux_answers(tmux, claude):
    assert pty_discover.claude_in_pane(SID) is True


def test_a_judgement_on_a_tab_without_a_claude_asks_tmux_once(tmux):
    assert sleep_sensors.gather(SID, 0).claude_running is False
    assert tmux.asked == ["list-panes"]


def test_a_tab_whose_session_tmux_says_is_gone_has_no_claude(tmux, monkeypatch):
    tmux.missing = True
    monkeypatch.setattr(unstarted, "_is_idle", lambda _sid, _meta: True)
    assert pty_discover.claude_in_pane(SID) is False
    assert unstarted.has_no_claude(SID) is True


@pytest.mark.parametrize("silent", [("list-panes",), READS], ids=["the panes are not told", "nothing is told"])
def test_the_first_message_types_nothing_into_a_claude_tmux_does_not_tell_of(opener, claude, silent):
    opener.silent.update(silent)
    answer = run(fm.launch_with_first_message(SID, "hello"))
    assert opener.keys == []
    assert answer == {"ok": False, "reason": "not_ready"}


@pytest.mark.parametrize("silent", [("list-panes",), READS], ids=["the panes are not told", "nothing is told"])
def test_a_message_of_another_tab_is_refused_and_types_nothing(opener, claude, silent):
    opener.silent.update(silent)
    with pytest.raises(HTTPException) as refused:
        run(am.wake_tab(SID))
    assert (refused.value.status_code, refused.value.detail["code"]) == (409, "agent_message_receiver_not_ready")
    assert opener.keys == []


@pytest.mark.parametrize("door", ["the first message", "a message of another tab"])
def test_a_send_refused_for_an_unknown_pane_is_told_apart_from_other_refusals(opener, claude, door):
    from backend.terminal import pane_refusal  # noqa: PLC0415
    opener.silent.update(READS)
    before = time.monotonic()
    with contextlib.suppress(HTTPException):
        run(fm.launch_with_first_message(SID, "hello") if door == "the first message" else am.wake_tab(SID))
    assert pane_refusal.since(SID, before)
    assert not pane_refusal.since(SID, time.monotonic() + 1) and not pane_refusal.since("ses_other", before)


def test_one_missed_answer_does_not_refuse_a_message(opener, claude):
    opener.silent_times = 1
    assert run(am.wake_tab(SID)) is False
    assert opener.keys == []


def test_a_tab_stays_reachable_while_the_pane_is_not_known(tmux, claude):
    tmux.silent.update(READS)
    assert run(am.tab_reachable(SID)) is True
    assert am.tab_needs_wake(SID) is False


def test_a_session_tmux_does_not_tell_of_is_not_read_as_gone(tmux, monkeypatch):
    # claude は居ないと答えた後で session の問いが時間切れになる形。 「端末が無い」と読むと、起こせると言ってしまう
    tmux.silent.add("has-session")
    monkeypatch.setattr(am, "uses_launcher", lambda _sid: True)
    assert runner.has_tmux_session(SID) is None
    monkeypatch.setattr(am, "_tab_running", lambda _sid: False)
    assert run(am._message_starts_claude(SID)) is False


def test_a_claude_whose_cwd_cannot_be_read_is_not_read_as_none(tmux, claude, monkeypatch):
    def denied(self):
        raise psutil.AccessDenied(self.pid)

    monkeypatch.setattr(psutil.Process, "cwd", denied)
    assert pty_discover.claude_in_pane(SID) is None
    assert pty_discover.scan_panes([SID])[SID] == (True, None)
    assert tab_stop.stop_claude(SID) is StopResult.PANE_UNKNOWN
    assert tmux.killed == [] and claude.poll() is None


def test_a_stop_leaves_the_claude_and_its_terminal(tmux, claude):
    tmux.silent.add("list-panes")
    assert tab_stop.stop_claude(SID) is StopResult.PANE_UNKNOWN
    assert tmux.killed == [] and claude.poll() is None


def test_a_tab_is_not_taken_for_one_without_a_claude_and_keeps_its_terminal(tmux, claude, monkeypatch):
    tmux.silent.add("list-panes")
    monkeypatch.setattr(unstarted, "_is_idle", lambda _sid, _meta: True)
    monkeypatch.setattr(unstarted, "resume_command_for", lambda _sid: None)
    assert unstarted.has_no_claude(SID) is False
    assert unstarted.is_unstarted_tab(SID) is False
    assert run(unstarted.settle_account_of_unstarted_tab(SID)) is False
    assert tmux.killed == []


def test_a_session_tmux_does_not_tell_of_is_not_taken_for_a_new_one(tmux, monkeypatch):
    # 新しいと読むと、 起動の命令が既に在る pane へ打たれる
    monkeypatch.setattr(runner, "ensure_tmux_resilience", lambda: None)
    monkeypatch.setattr(runner, "clean_server_environment", lambda: None)
    tmux.silent.add("has-session")
    assert runner._prepare_tmux(SID) is False
    tmux.silent.clear()
    assert runner._prepare_tmux(SID) is False
    tmux.missing = True
    assert runner._prepare_tmux(SID) is True


def _watch(**kwargs) -> None:
    run(runner._autoresume_watchdog(SID, "main", initial_delay=0, max_wait=0.02, interval=0.01, **kwargs))


def test_the_autoresume_watchdog_types_nothing_while_the_pane_stays_unknown(tmux, claude, monkeypatch, caplog):
    monkeypatch.setattr(input_ready, "LAUNCH_GIVE_UP_SEC", 0.1)
    tmux.silent.add("list-panes")
    _watch()
    assert tmux.keys == []
    assert "nothing typed" in caplog.text


@pytest.mark.parametrize("claude_runs", [False, True], ids=["no claude", "a claude"])
def test_the_autoresume_watchdog_waits_for_the_answer_of_tmux(tmux, request, claude_runs):
    # 見張りの上限の時点で分からなくても諦めず、 答えが来てから打つか終わる
    if claude_runs:
        request.getfixturevalue("claude")
    tmux.silent_times = 8
    _watch()
    assert bool(tmux.keys) is not claude_runs


def test_a_launch_under_way_is_not_dropped(tmux):
    tmux.silent.update(READS)
    input_ready.mark_starting(SID)
    run(fm.settle_restored_launches([SID]))
    assert not input_ready.is_ready(SID)


def test_a_message_kept_for_a_window_is_not_dropped(tmux, claude):
    tmux.silent.add("list-panes")
    assert run(window_hold_wiring._tab_has_claude(SID)) is True


def test_no_request_to_move_is_taken_back_while_the_pane_is_not_known(tmux, claude):
    tmux.silent.add("list-panes")
    taken = fallback_sensors.read_tab_break(SID)
    assert not taken.at_break
    assert not fallback_judgement.is_held_after_its_answer(blocked_by=taken.blocked_by, stopped_by_limit=False,
                                                           asked_at=1.0)


def test_the_background_commands_are_not_read_as_none(tmux, claude, tmp_path):
    tmux.silent.add("list-panes")
    assert rollover.background_shells(SID, tmp_path / "record.jsonl").is_seen is False


def test_an_api_error_waits_while_the_pane_is_not_known(tmux, claude, monkeypatch):
    tmux.silent.add("list-panes")
    stop = SimpleNamespace(uuid="row-1", at=1000.0)
    monkeypatch.setattr(error_sensors, "facts_of_tab",
                        lambda _meta: SimpleNamespace(error_stop=stop, error_streak=0, last_row_at=1000.0))
    monkeypatch.setattr(error_sensors, "takes_asks", lambda _sid: False)
    monkeypatch.setattr(error_sensors, "_may_run", lambda _meta, _rows, _now: True)
    meta = SessionDef(id=SID, agent_id="agent_a", title="tab", created_at=0)
    assert error_sensors.look_at_tab(meta, 1001.0, rows=[]).answer == error_judgement.WAIT
