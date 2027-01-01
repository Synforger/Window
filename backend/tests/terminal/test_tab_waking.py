"""The one wake of a tab (`terminal/tab_waking.py`), and what reaches a sleeping tab through it: a send of the screen, a
send with attachments, the `/wake` door, a message of another tab, and what the lists show meanwhile.

No tmux and no claude run. The terminal's start types the reopening (`seen.launches`), the claude announces itself after
`seen.announce_after` and draws its screen a little later; a text typed before the screen is drawn is lost (`seen.lost`).
"""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import backend.routes.agent_messages as am
import backend.routes.overview as overview
import backend.routes.sessions as sessions
import backend.sleep.sleeper as sleeper
import backend.terminal.first_message as first_message
import backend.terminal.receipt as receipt
import backend.terminal.routes as routes
from backend._common.state import SessionDef, SleepMark, sessions_overview
from backend._internal import stop_signal
from backend._internal.stop_signal import BackendStopping
from backend.terminal import input_ready, launch_give_up, launch_stall, tab_waking

SID = "ses_asleep"
WAIT_SEC = 3.0


@pytest.fixture
def seen(monkeypatch, isolated_state, agent_folder) -> SimpleNamespace:
    """A sleeping tab (no terminal, no claude) whose wake work is registered as at the backend's start."""
    seen = SimpleNamespace(claude=False, screen=False, launches=0, typed=[], lost=[], told=[], move_attempts=0, moves=0,
                           move_answers=[], move_takes=0.0, move_gate=None, moving=False, announce_after=0.03, announces=True,
                           meta=None, tasks=[])
    seen.meta = SessionDef(id=SID, agent_id="agent_a", title="asleep", created_at=0,
                           sleep=SleepMark(claude_sid="c1", record="/record.jsonl", slept_at=1))
    isolated_state.sessions_meta[SID] = seen.meta

    async def announce() -> None:
        await asyncio.sleep(seen.announce_after)
        if not seen.announces:
            return
        seen.claude, seen.meta.sleep = True, None
        input_ready.mark_ready(SID)
        await asyncio.sleep(0.03)
        seen.screen = True

    async def start(_sid, **_options) -> None:
        if seen.claude or input_ready.launching(SID):
            return
        seen.launches += 1
        input_ready.mark_starting(SID)
        seen.tasks.append(asyncio.create_task(announce()))

    async def move(_sid, **_options) -> bool:
        """A move between accounts that is needed once: while one call makes it, another finds the tab claimed."""
        seen.move_attempts += 1
        if seen.move_answers:
            return seen.move_answers.pop(0)
        if seen.moving:
            return False
        if seen.moves == 0:
            seen.moving = True
            await asyncio.sleep(seen.move_takes)
            if seen.move_gate is not None:
                await seen.move_gate.wait()
            seen.moves, seen.moving = 1, False
        return True

    async def screen_up(_sid) -> bool:
        while not seen.screen:
            await asyncio.sleep(0.005)
        return True

    async def body(_sid, text, key=None, **_options) -> dict:
        (seen.typed if seen.screen else seen.lost).append(text)
        return {"ok": True, "confirmed": True}

    async def nothing(*_args, **_options) -> None:
        return None

    for module in (am, first_message):
        monkeypatch.setattr(module, "ensure_pty_session_for", start)
        monkeypatch.setattr(module, "move_before_reopening", move)
        monkeypatch.setattr(module, "claude_in_pane", lambda _sid: seen.claude)
        monkeypatch.setattr(module, "uses_launcher", lambda _sid: False)
    monkeypatch.setattr(tab_waking, "claude_in_pane", lambda _sid: seen.claude, raising=False)
    monkeypatch.setattr(am, "has_tmux_session", lambda _sid: False)
    monkeypatch.setattr(am, "_tab_running", lambda _sid: seen.claude)
    monkeypatch.setattr(am, "register_claude_when_ready", nothing)
    for module in (am, receipt):
        monkeypatch.setattr(module, "wait_for_claude_screen", screen_up)
    monkeypatch.setattr(receipt, "jsonl_path_for_session", lambda _sid: None)
    monkeypatch.setattr(routes, "_require_session", lambda _sid: None)
    monkeypatch.setattr(routes, "_send_body", body)
    monkeypatch.setattr(first_message.jsonl_event_broadcaster, "publish",
                        lambda sid, event: seen.told.append((sid, event.get("type"), event.get("send_id"))))
    monkeypatch.setattr(input_ready, "LAUNCH_LOOK_SEC", 0.005)
    monkeypatch.setattr(am, "MOVE_RETRY_SEC", 0, raising=False)
    monkeypatch.delenv("CPC_E2E", raising=False)
    am.register_wake_work()
    yield seen
    tab_waking.register(None)
    tab_waking.forget_all()
    first_message._held.pop(SID, None)
    first_message._typers.pop(SID, None)
    sleeper._falling_asleep.discard(SID)
    input_ready.forget(SID)
    stop_signal.accept_work()


def _run(scenario):
    return asyncio.run(asyncio.wait_for(scenario(), WAIT_SEC))


async def _send(text: str, send_id: str | None = None) -> dict:
    return await routes.pty_send(SID, {"text": text, "enter": True}, send_id)


async def _settle() -> None:
    """Until no wake runs and no held message is left to type."""
    while tab_waking.running(SID) is not None or first_message._typers:
        await asyncio.sleep(0.005)


def _refusal(error: pytest.ExceptionInfo) -> tuple[int, str]:
    return error.value.status_code, error.value.detail["code"]


# --- a send to a sleeping tab ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("door", ["launcher", "no launcher", "attachments"])
def test_a_message_to_a_sleeping_tab_wakes_it_and_is_typed_once_with_no_screen_that_opened_it(seen, monkeypatch, door):
    monkeypatch.setattr(first_message, "uses_launcher", lambda _sid: door == "launcher")

    async def scenario():
        if door == "attachments":
            answer = await routes._send_with_attachments(SID, "look [file]", "send-1", voice=None)
        else:
            answer = await _send("look [file]", "send-1")
        await _settle()
        return answer

    answer = _run(scenario)
    assert answer["launched"] and answer["hold_id"]
    assert (seen.typed, seen.lost, seen.launches) == (["look [file]"], [], 1)


def test_messages_sent_right_after_the_wake_door_before_any_launch_are_held_and_typed_in_order(seen):
    async def scenario():
        seen.move_gate = asyncio.Event()               # the move is not over until both messages are held
        await sessions.post_wake(SID)
        first = await _send("first")
        second = await _send("second")
        assert seen.launches == 0                      # nothing is typed into a pane yet
        seen.move_gate.set()
        await _settle()
        return first, second

    first, second = _run(scenario)
    assert first["launched"] and second["launched"]
    assert (seen.typed, seen.lost, seen.launches) == (["first", "second"], [], 1)


def test_a_message_of_another_tab_the_wake_door_and_a_send_move_and_launch_the_tab_once(seen):
    seen.move_takes = 0.05

    async def another_tab():
        woke = await am.wake_tab(SID)
        return await am.deliver_message(SID, "from a tab", woke, hold=True, sender="ses_other")

    async def scenario():
        delivering = asyncio.create_task(another_tab())
        await sessions.post_wake(SID)
        await _send("from the screen")
        await delivering
        await _settle()

    _run(scenario)
    assert (seen.moves, seen.launches, seen.lost) == (1, 1, [])
    assert sorted(seen.typed) == ["from a tab", "from the screen"]


def test_a_sleeping_tab_whose_claude_is_in_its_terminal_takes_a_message_at_once_and_is_not_woken(seen):
    seen.claude = seen.screen = True

    async def scenario():
        return await _send("hello")

    assert "launched" not in _run(scenario)
    assert (seen.typed, seen.launches, seen.move_attempts) == (["hello"], 0, 0)


def test_a_held_message_is_not_held_again_after_a_wake_that_started_nothing(seen, monkeypatch):
    wakes: list[str] = []

    async def started_nothing(tab_id: str) -> bool:
        wakes.append(tab_id)
        return True                                    # the mark stays and no claude runs: the typing starts one

    monkeypatch.setattr(am, "_wake", started_nothing)
    am.register_wake_work()
    seen.screen = True

    async def scenario():
        await _send("hello")
        await _settle()

    _run(scenario)
    assert (seen.typed, wakes) == (["hello"], [SID])


# --- the rows of the wake --------------------------------------------------------------------------------------------

def test_a_message_sent_while_the_tab_falls_asleep_is_typed_once_the_tab_is_woken_again(seen):
    seen.claude = seen.screen = True                   # the claude that is ending still runs
    sleeper._falling_asleep.add(SID)

    async def scenario():
        answer = await _send("hello")
        await asyncio.sleep(0.05)
        assert (seen.typed, seen.lost, seen.launches) == ([], [], 0)
        seen.claude = seen.screen = False              # the sleep is over
        sleeper._falling_asleep.discard(SID)
        await _settle()
        return answer

    assert _run(scenario)["launched"]
    assert (seen.typed, seen.launches) == (["hello"], 1)


def test_a_move_that_another_feature_holds_is_asked_for_again(seen):
    seen.move_answers = [False, False, False]

    async def scenario():
        return await am.wake_tab(SID)

    assert _run(scenario) is True
    assert (seen.move_attempts, seen.launches) == (4, 1)


def test_a_move_that_is_never_free_fails_the_wake_and_tells_each_held_message_it_was_not_taken(seen):
    seen.move_answers = [False] * 40

    async def scenario():
        waiting = asyncio.create_task(am.wake_tab(SID))
        await _send("first", "send-1")
        await _send("second", "send-2")
        with pytest.raises(HTTPException) as error:
            await waiting
        await _settle()
        return error

    assert _refusal(_run(scenario)) == (409, "agent_message_receiver_not_ready")
    assert seen.told == [(SID, "send_failed", "send-1"), (SID, "send_failed", "send-2")]
    assert (seen.typed, seen.lost, seen.launches, seen.move_attempts) == ([], [], 0, 1 + am.MOVE_RETRIES)
    assert tab_waking.state_of(SID) == tab_waking.FAILED


def test_a_claude_slower_than_the_old_limit_is_still_waited_for(seen, monkeypatch):
    monkeypatch.setattr(am, "LAUNCH_DISCOVER_SEC", 0.01)
    seen.announce_after = 0.1

    async def scenario():
        return await am._wake(SID)

    assert _run(scenario) is True and seen.launches == 1


def test_a_claude_that_never_announces_itself_is_given_up_and_the_held_message_is_not_taken(seen, monkeypatch):
    monkeypatch.setattr(input_ready, "LAUNCH_GIVE_UP_SEC", 0.1)
    seen.announces = False

    async def scenario():
        await _send("hello", "send-1")
        await _settle()

    _run(scenario)
    assert seen.told == [(SID, "send_failed", "send-1")]
    assert (seen.typed, seen.lost, seen.launches) == ([], [], 1)
    assert not input_ready.launching(SID) and tab_waking.state_of(SID) == tab_waking.FAILED


@pytest.mark.parametrize("look, words", [
    (launch_stall.PaneLook(has_terminal=True, runs_claude=True, screen="❯ 1. Yes, I trust this folder"),
     "起動しませんでした。 起動の窓 (folder の信頼) で止まっています。 もう一度送ってください"),
    (launch_stall.PaneLook(has_terminal=True, runs_claude=False), "起動しませんでした。 もう一度送ってください"),
])
def test_a_sender_is_told_what_a_given_up_launch_stopped_at(seen, monkeypatch, look, words):
    monkeypatch.setattr(input_ready, "LAUNCH_GIVE_UP_SEC", 0.1)
    monkeypatch.setattr(launch_give_up, "_look", lambda _sid: look)
    seen.announces = False

    async def scenario():
        with pytest.raises(HTTPException) as error:
            await am._wake(SID)
        return error

    error = _run(scenario)
    assert _refusal(error) == (409, "agent_message_receiver_not_ready")
    assert error.value.detail["message"].endswith(words)


def test_a_slow_look_at_a_given_up_launch_does_not_hold_the_sender(seen, monkeypatch):
    monkeypatch.setattr(input_ready, "LAUNCH_GIVE_UP_SEC", 0.1)
    monkeypatch.setattr(launch_give_up, "WHY_WAIT_SEC", 0.05)
    looked = threading.Event()
    monkeypatch.setattr(launch_give_up, "_look", lambda _sid: looked.wait(WAIT_SEC))
    seen.announces = False

    async def scenario():
        with pytest.raises(HTTPException) as error:
            await am._wake(SID)
        looked.set()
        await launch_give_up.written()
        return error

    assert _run(scenario).value.detail["message"].endswith("起動しませんでした。 もう一度送ってください")


def test_a_typing_whose_wake_failed_is_answered_as_not_typed(seen):
    seen.move_answers = [False] * 40

    async def scenario():
        return await receipt.type_and_confirm(SID, "hello")

    assert _run(scenario).stage is receipt.Stage.NOT_TYPED


def test_a_caller_that_waited_long_enough_is_refused_while_the_wake_goes_on(seen, monkeypatch):
    for module, name in ((sleeper, "FALLING_ASLEEP_WAIT_SEC"), (am, "LAUNCH_DISCOVER_SEC"), (am, "SCREEN_WAIT_SEC")):
        monkeypatch.setattr(module, name, 0.01)
    seen.announce_after = 0.2

    async def scenario():
        with pytest.raises(HTTPException) as error:
            await am.wake_tab(SID)
        still_waking = tab_waking.running(SID) is not None
        await _settle()
        return error, still_waking

    error, still_waking = _run(scenario)
    assert _refusal(error) == (409, "agent_message_receiver_not_ready")
    assert still_waking and seen.screen and seen.launches == 1


def test_a_stop_of_the_backend_ends_every_wait_for_the_wake(seen):
    seen.announces = False

    async def scenario():
        waiting = [asyncio.create_task(am.wake_tab(SID)) for _ in range(2)]
        while not seen.launches:                       # `_run` caps the wait
            await asyncio.sleep(0.005)
        stop_signal.end_work()
        return await asyncio.gather(*waiting, return_exceptions=True)

    assert [type(answer) for answer in _run(scenario)] == [BackendStopping, BackendStopping]
    assert seen.launches == 1


# --- the door ----------------------------------------------------------------------------------------------------------

def test_the_wake_door_wakes_a_sleeping_tab_once_and_answers_without_waiting(seen):
    async def scenario():
        first = await sessions.post_wake(SID)
        second = await sessions.post_wake(SID)
        assert not seen.screen                         # answered while the wake still runs
        await _settle()
        return first, second

    assert _run(scenario) == ({"ok": True, "opened": True}, {"ok": True, "opened": True})
    assert seen.launches == 1


def test_the_wake_door_wakes_a_tab_that_is_being_put_to_sleep(seen):
    seen.meta.sleep = None                             # decided, and the mark not written yet
    seen.claude = True
    sleeper._falling_asleep.add(SID)

    async def scenario():
        answer = await sessions.post_wake(SID)
        sleeper._falling_asleep.discard(SID)
        await _settle()
        return answer

    assert _run(scenario) == {"ok": True, "opened": True}


@pytest.mark.parametrize("claude", [True, False], ids=["its claude runs", "it has no claude and does not sleep"])
def test_the_wake_door_leaves_a_tab_that_does_not_sleep(seen, claude):
    seen.meta.sleep, seen.claude = None, claude

    async def scenario():
        return await sessions.post_wake(SID)

    assert _run(scenario) == {"ok": True, "opened": False}
    assert (seen.launches, seen.move_attempts) == (0, 0)


def test_the_wake_door_does_not_know_a_tab_that_is_not_there(seen):
    async def scenario():
        with pytest.raises(HTTPException) as error:
            await sessions.post_wake("ses_gone")
        return error.value.status_code

    assert _run(scenario) == 404


# --- what the lists show ---------------------------------------------------------------------------------------------

def _row() -> tuple[bool, str | None]:
    row = overview._build_sessions_overview()[SID]
    return row["asleep"], row["wake"]


def test_a_wake_for_a_message_is_shown_as_waking_until_it_is_over(seen):
    async def scenario():
        told = sessions_overview.subscribe()
        rows = [_row()]
        try:
            waiting = asyncio.create_task(am.wake_tab(SID))
            await asyncio.wait_for(told.wait(), 1.0)       # the lists are told at the start of the wake
            rows.append(_row())
            await waiting
            rows.append(_row())
        finally:
            sessions_overview.unsubscribe(told)
        return rows

    assert _run(scenario) == [(True, None), (True, "waking"), (False, None)]


def test_a_launch_that_another_door_typed_into_a_sleeping_tab_is_shown_as_waking(seen):
    async def scenario():
        input_ready.mark_starting(SID)                 # the terminal's screen, or a move between accounts
        return _row()

    assert _run(scenario) == (True, "waking")


def test_a_failed_wake_is_shown_until_the_next_try(seen):
    seen.move_answers = [False] * 11

    async def scenario():
        with pytest.raises(HTTPException):
            await am.wake_tab(SID)
        failed = _row()
        await sessions.post_wake(SID)
        again = _row()
        await _settle()
        return failed, again, _row()

    assert _run(scenario) == ((True, "failed"), (True, "waking"), (False, None))


def test_a_running_tab_that_takes_a_message_is_never_shown_as_waking(seen):
    seen.meta.sleep, seen.claude, seen.screen = None, True, True

    async def scenario():
        waiting = asyncio.create_task(am.wake_tab(SID))
        rows = [_row()]
        await asyncio.sleep(0)
        rows.append(_row())
        return await waiting, rows

    assert _run(scenario) == (False, [(False, None), (False, None)])
