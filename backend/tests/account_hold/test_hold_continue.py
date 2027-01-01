"""The operator continues the tabs the account hold stopped (`hold_continue.py`, `POST /accounts/{account}/continue`)."""
from __future__ import annotations

import logging

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from backend._common.state import SleepMark, register_session
from backend.account_fallback.fallback_sensors import TabBreak
from backend.account_hold import hold_continue, hold_resume
from backend.account_hold import hold_patrol as patrol
from backend.account_hold.hold_continue import StillAtLine, continue_account
from backend.account_hold.hold_envelope import CONTINUE, continue_envelope
from backend.jsonl.jsonl_predicates import CLIENT_NOTICE_OPENING
from backend.routes import account_hold as account_hold_routes
from backend.terminal.receipt import Stage
from backend.tests.account_hold.conftest import accounts, usage_row
from backend.tests.async_run import run
from backend.tests.limit_samples import use_accounts


def _held(tab, at=100.0, owes=True):
    """`tab` was stopped at `at`; `owes`: it had work left (it was asked to come to a break, or a limit stopped it)."""
    tab.held_at = at
    tab.owes_carry_on = owes
    tab.sleep = SleepMark(claude_sid="c1", record="/r.jsonl", slept_at=1)


def test_the_tabs_of_the_account_that_were_stopped_are_sent_the_message_and_lose_their_mark(env, caplog):
    _held(env.tab)
    free = register_session("agent_a", "not stopped", account_id="personal")
    env.rows = [usage_row(seven=10)]
    caplog.set_level(logging.INFO, logger=hold_continue.logger.name)
    result = run(continue_account("personal"))
    assert (result.continued, result.failed) == ((env.tab.id,), ())
    [(session_id, text)] = env.sent
    assert session_id == env.tab.id and text.splitlines()[0] == CLIENT_NOTICE_OPENING
    assert f'<account-hold phase="{CONTINUE}" account="personal">' in text
    assert env.tab.held_at is None and free.held_at is None
    assert f"account hold: continued session={env.tab.id} account=personal" in caplog.text


def test_it_is_refused_while_the_usage_is_still_at_the_line_and_nothing_changes(env):
    _held(env.tab)
    env.rows = [usage_row(seven=70)]
    with pytest.raises(StillAtLine) as refused:
        run(continue_account("personal"))
    assert refused.value.line_pct == 70
    assert env.sent == [] and env.tab.held_at == 100.0


def test_the_tabs_of_another_account_are_not_continued(env):
    _held(env.other)
    env.rows = [usage_row(seven=10)]
    assert run(continue_account("personal")).continued == () and env.other.held_at == 100.0 and env.sent == []


def test_a_tab_that_did_not_take_the_message_keeps_its_mark(env):
    _held(env.tab)
    env.rows = [usage_row(seven=10)]
    env.deliver = False
    result = run(continue_account("personal"))
    assert (result.continued, result.failed) == ((), (env.tab.id,)) and env.tab.held_at == 100.0


def _come_up_and_carry_on(env, monkeypatch) -> None:
    """The claude of the tab announced itself (its sleep mark is off), and the patrol looks, at a break."""
    env.tab.sleep = None
    monkeypatch.setattr(hold_resume, "read_tab_break", lambda _sid: TabBreak(None, ()))
    run(patrol.tick())
    run(patrol.tick())


def _refused(env, monkeypatch, *, came_up: bool) -> list[str]:
    """The first typing to the tab is refused and types nothing: with `came_up` its claude runs by then, else it is
    still on its way. → what was typed to it afterwards."""
    typed: list[str] = []
    refused: list[str] = []

    async def send(session_id, text, **_kwargs):
        if not refused:
            refused.append(text)
            if came_up:
                env.tab.sleep = None
            return Stage.NOT_TYPED
        typed.append(text)
        return Stage.DELIVERED
    for module in (hold_continue, hold_resume):
        monkeypatch.setattr(module, "send_to_tab", send)
    return typed


def test_a_tab_that_came_up_without_taking_the_message_is_not_stopped_again_and_still_gets_it(env, monkeypatch):
    _held(env.tab)
    env.rows = [usage_row(seven=10)]
    typed = _refused(env, monkeypatch, came_up=True)
    assert run(continue_account("personal")).failed == (env.tab.id,)
    assert (env.tab.held_at, env.tab.owes_carry_on) == (None, True)
    _come_up_and_carry_on(env, monkeypatch)
    assert typed == [continue_envelope("personal", stopped=False)] and not env.tab.owes_carry_on


def test_a_tab_whose_claude_comes_up_after_the_typing_gave_up_still_gets_the_message(env, monkeypatch):
    # a wake is waited for 105 seconds and goes on for as long as the launch may take: the refusal comes first
    _held(env.tab)
    env.rows = [usage_row(seven=10)]
    typed = _refused(env, monkeypatch, came_up=False)
    assert run(continue_account("personal")).failed == (env.tab.id,)
    assert (env.tab.held_at, env.tab.owes_carry_on) == (100.0, True)        # still asleep: stopped as before
    env.rows = [usage_row(seven=90)]                                         # no look continues it meanwhile
    env.blocked_by = ("processes_running",)                                  # nor stops it again at once
    _come_up_and_carry_on(env, monkeypatch)
    assert env.tab.held_at is None
    env.rows = [usage_row(seven=10)]
    run(patrol.tick())
    assert typed == [continue_envelope("personal", stopped=False)]


def test_a_tab_a_person_wakes_after_a_continue_that_reached_it_owes_nothing_at_its_next_stop(env, monkeypatch):
    _held(env.tab)
    env.rows = [usage_row(seven=10)]
    env.deliver = False
    run(continue_account("personal"))                                       # put back, and remembered
    env.deliver = True
    run(continue_account("personal"))                                       # reached: forgotten
    _held(env.tab, at=200.0)
    env.rows = [usage_row(seven=90)]
    env.blocked_by = ("processes_running",)
    env.tab.sleep = None                                                    # a person opens it
    run(patrol.tick())
    assert (env.tab.held_at, env.tab.owes_carry_on) == (None, False)


def test_the_stop_and_the_debt_are_saved_as_gone_before_the_message_is_typed(env, monkeypatch):
    # what a backend stopped after the typing reads back: nothing that would have it typed again
    _held(env.tab)
    env.rows = [usage_row(seven=10)]
    saved: list[tuple] = []
    at_typing: list[tuple] = []
    monkeypatch.setattr(hold_continue, "save_sessions_meta",
                        lambda: saved.append((env.tab.held_at, env.tab.owes_carry_on)))

    async def send(session_id, text, **_kwargs):
        at_typing.append(saved[-1] if saved else None)
        return Stage.DELIVERED
    monkeypatch.setattr(hold_continue, "send_to_tab", send)
    run(continue_account("personal"))
    assert at_typing == [(None, False)]


def test_a_tab_a_move_opened_is_not_awake_until_its_claude_announced_itself(env):
    _held(env.tab)
    env.rows = [usage_row(seven=90)]
    env.blocked_by = ("claude_not_running",)
    env.tab.sleep, env.tab.launch_owed = None, True                          # moved by a wake, no claude yet
    run(patrol.tick())
    assert (env.tab.held_at, env.tab.owes_carry_on) == (100.0, True)
    env.tab.launch_owed = False                                              # it announced itself
    run(patrol.tick())
    assert (env.tab.held_at, env.tab.owes_carry_on) == (None, False)         # a person woke it: nothing is owed


def test_the_message_to_a_tab_that_is_not_held_fits_one_asked_to_stop_and_one_moved():
    assert "途中だった作業を続けてください。区切りを頼まれていた時も、止まらずにこのまま続けます" in \
        continue_envelope("personal", stopped=False)


def test_an_account_without_a_hold_is_continued_without_a_line_to_check(env, monkeypatch):
    from backend.tests.limit_samples import use_accounts
    use_accounts(monkeypatch, {"personal": {"env": {}}})
    _held(env.tab)
    env.rows = [usage_row(seven=100)]
    assert run(continue_account("personal")).continued == (env.tab.id,)


def test_a_log_that_says_nothing_holds_the_tabs_back(env):
    _held(env.tab)
    env.rows = []
    with pytest.raises(StillAtLine):                                  # not known is not clear
        run(continue_account("personal"))
    assert env.sent == [] and env.tab.held_at == 100.0


def test_a_tab_stopped_with_nothing_left_to_do_is_released_without_a_message(env):
    _held(env.tab, owes=False)
    env.rows = [usage_row(seven=10)]
    assert run(continue_account("personal")).continued == (env.tab.id,)
    assert env.sent == [] and env.tab.held_at is None and env.tab.sleep is not None      # it sleeps on


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(account_hold_routes.router)
    return TestClient(app)


def test_the_route_continues_the_tabs_and_names_them(env, client):
    _held(env.tab)
    env.rows = [usage_row(seven=10)]
    answer = client.post("/accounts/personal/continue")
    assert answer.status_code == 200 and answer.json() == {"continued": [env.tab.id], "failed": []}


def test_the_route_answers_409_while_the_usage_is_at_the_line(env, client):
    _held(env.tab)
    env.rows = [usage_row(seven=95)]
    answer = client.post("/accounts/personal/continue")
    assert answer.status_code == 409
    assert answer.json()["detail"]["code"] == "still_at_line" and answer.json()["detail"]["params"] == {"line_pct": 70}
    assert env.tab.held_at == 100.0


def test_the_route_answers_404_for_an_account_that_is_not_configured(env, client):
    assert client.post("/accounts/nobody/continue").status_code == 404


def test_it_is_refused_while_the_5_hours_are_at_their_line_and_the_answer_names_that_line(env, monkeypatch):
    use_accounts(monkeypatch, accounts(five_hour_at_pct=95))
    _held(env.tab)
    env.rows = [usage_row(five=95, seven=10)]
    with pytest.raises(StillAtLine) as refused:
        run(continue_account("personal"))
    assert refused.value.line_pct == 95
    assert env.sent == [] and env.tab.held_at == 100.0
    env.rows = [usage_row(five=94, seven=10)]
    assert run(continue_account("personal")).continued == (env.tab.id,)
