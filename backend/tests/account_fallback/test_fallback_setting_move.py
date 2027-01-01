"""A tab whose account the table of accounts by tier changed moves at its next break, warm or not, and a tab that keeps
answering is asked once to come to one (`fallback_patrol.py`, `fallback_judgement.py`, `accounts/tier_accounts.py`).

The table is written and applied for real, and the move is the real one (the fixture of `conftest.py`).
"""
from __future__ import annotations

import hashlib
import json
import logging
import time

import pytest

import backend._common.config as config
import backend.account_fallback.fallback_envelope as envelope
import backend.account_fallback.fallback_judgement as judgement
import backend.account_fallback.fallback_patrol as patrol
import backend.account_hold.hold_continue as hold_continue
import backend.account_hold.hold_resume as hold_resume
import backend.account_hold.new_conversation_account as unstarted
from backend._common.state import SleepMark, sessions_meta
from backend.account_fallback.fallback_sensors import TabBreak
from backend.account_hold.hold_envelope import continue_envelope
from backend.account_hold.hold_settings import read_rules as read_hold_rules
from backend.accounts import tier_accounts
from backend.accounts.account_move import move_tab_account, write_account_only
from backend.accounts.tab_claim import claimed
from backend.tests.account_fallback.conftest import accounts_with_fallback, usage_row
from backend.tests.async_run import run
from backend.tests.limit_samples import use_accounts

TIER = "tiers/C"
MARK = hashlib.sha256(TIER.encode()).hexdigest()[:12]
ANSWERING = ("turn_open",)


def _write_row(monkeypatch, account: str, only: bool) -> None:
    """Write the row of the tab's tier: its tabs (and children) belong to `account`, kept on it when `only`."""
    row = {"label": "C", "parent": account, "child": account,
           **({"only": {"parent": account, "child": account}} if only else {})}
    merged = {**config.get_config(), "tier_accounts": {"tiers": {MARK: row}}}

    def get_config() -> dict:
        return merged
    get_config.cache_clear = lambda: None
    monkeypatch.setattr(config, "get_config", get_config)


@pytest.fixture
def tiered(env, monkeypatch):
    """The tab of `env` is in a tier the table speaks for. `env.save(account, only=…)` writes the row of the tier and
    puts it onto the tabs; `env.on(account)` puts the tab on `account` as its own."""
    env.tab.tier = TIER
    monkeypatch.setattr(config, "AGENTS", {env.tab.agent_id: {"cwd": "/work/cwd", "launcher": True}}, raising=False)
    monkeypatch.setattr(hold_continue, "send_to_tab", patrol.send_to_tab)
    monkeypatch.setattr(hold_resume, "read_tab_break", patrol.read_tab_break)

    def save(account: str, *, only: bool = False):
        _write_row(monkeypatch, account, only)
        return tier_accounts.apply_to_tabs()

    def on(account: str) -> None:
        env.tab.account_id, env.tab.fallback_from = account, None
    env.save, env.on = save, on
    env.rows = [usage_row(five=10)]
    return env


def _pair(env) -> tuple[str, str | None]:
    return env.tab.account_id, env.tab.fallback_from


def _texts(env) -> list[str]:
    return [text for _sid, text in env.sent]


def _asks(env) -> list[str]:
    return [text for text in _texts(env) if 'phase="pause"' in text]


def _look(times: int = 1) -> list[list[str]]:
    return [run(patrol.tick()) for _ in range(times)]


def _carry_on_look(env) -> list[str]:
    """One look of the hold patrol at the tabs that are owed a message to carry on."""
    return run(hold_resume.carry_on_owed(env.rows, read_hold_rules(), time.time()))


# --- where the tab goes ---

def test_a_tab_the_setting_sends_to_the_personal_account_moves_at_the_next_break(tiered):
    tiered.save("personal")
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == ("personal", None)


@pytest.mark.parametrize("only", [False, True])
def test_a_tab_the_setting_sends_to_work_moves_at_the_next_break_though_its_cache_is_warm(tiered, only):
    tiered.on("personal")
    tiered.save("work", only=only)
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == ("work", None)
    assert tiered.sent == []                                          # it was at a break: nothing to carry on from


def test_a_tab_the_setting_keeps_on_work_goes_there_though_work_is_at_its_line(tiered):
    tiered.on("personal")
    tiered.rows = [usage_row(five=100)]
    tiered.save("work", only=True)
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == ("work", None)


def test_a_tab_the_setting_sends_to_work_above_the_line_ahead_stays_and_later_waits_for_a_cold_cache(
        tiered, monkeypatch):
    use_accounts(monkeypatch, accounts_with_fallback(ahead_pct=5))
    tiered.on("personal")
    tiered.rows = [usage_row(five=92)]
    tiered.save("work")
    assert _look() == [[]] and _pair(tiered) == ("personal", "work")
    assert tiered.tab.moves_at_break is False
    tiered.rows = [usage_row(five=10)]
    assert _look() == [[]] and _pair(tiered) == ("personal", "work")    # the return is an ordinary one: warm, it waits
    tiered.cold()
    assert _look() == [[tiered.tab.id]]


def test_a_tab_the_setting_sends_to_work_of_unknown_usage_stays_until_the_usage_is_known(tiered):
    tiered.on("personal")
    tiered.rows = []
    tiered.save("work")
    assert _look() == [[]] and tiered.tab.moves_at_break is True
    tiered.rows = [usage_row(five=10)]
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == ("work", None)


def test_a_tab_already_on_the_account_the_setting_names_is_not_marked(tiered):
    tiered.save("work")
    assert tiered.tab.moves_at_break is False and _look() == [[]]


def test_a_return_the_setting_did_not_cause_still_waits_for_a_cold_cache(tiered):
    tiered.tab.account_id, tiered.tab.fallback_from = "personal", "work"          # moved there at the line
    tiered.save("work")
    assert tiered.tab.moves_at_break is False
    assert _look() == [[]] and _pair(tiered) == ("personal", "work")


def test_changing_the_setting_again_before_the_move_ends_on_the_last_account(tiered):
    tiered.on("personal")
    tiered.save("personal", only=True)
    tiered.save("work", only=True)
    tiered.save("work")
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == ("work", None)


def test_a_setting_taken_back_before_the_move_moves_nothing(tiered):
    tiered.save("personal", only=True)
    tiered.save("work", only=True)
    tiered.save("work")
    assert tiered.tab.moves_at_break is False
    assert _look() == [[]] and _pair(tiered) == ("work", None)


# --- the mark ---

def test_the_mark_is_stored_with_the_tab_and_not_written_again_by_the_same_setting(tiered, isolated_state):
    tiered.on("personal")
    tiered.save("work")
    assert isolated_state._load_sessions_meta()[tiered.tab.id].moves_at_break is True
    tiered.tab.moves_at_break = False
    tiered.save("work")
    assert tiered.tab.moves_at_break is False


@pytest.mark.parametrize("writer", [
    lambda env: write_account_only(env.tab, "personal", fallback_from="work"),
    lambda env: run(move_tab_account(env.tab.id, "work", fallback_from=None)),
    lambda env: run(move_tab_account(env.tab.id, "personal", pin=True)),
])
def test_writing_the_account_of_the_tab_takes_the_mark_off_and_a_warm_tab_then_stays(tiered, writer):
    tiered.on("personal")
    tiered.save("work")
    writer(tiered)
    assert tiered.tab.moves_at_break is False
    written = _pair(tiered)
    assert _look() == [[]] and _pair(tiered) == written


def test_a_new_conversation_that_starts_on_the_account_takes_the_mark_off(tiered, monkeypatch):
    monkeypatch.setattr(unstarted, "read_all_rate_limits_tail", lambda: tiered.rows)
    tiered.on("personal")
    tiered.save("work", only=True)
    assert unstarted.choose_account_for_new_conversation(tiered.tab.id) == "work"
    assert tiered.tab.moves_at_break is False


def test_pinning_the_tab_takes_the_mark_off(tiered):
    tiered.on("personal")
    tiered.rows = []
    tiered.save("work")
    tiered.tab.account_pinned = True
    tiered.blocked_by = ANSWERING
    _look()
    assert tiered.tab.moves_at_break is False


def test_taking_the_pin_off_marks_a_tab_that_runs_elsewhere_than_the_account_it_belongs_to(tiered):
    tiered.save("work")
    tiered.tab.account_id, tiered.tab.fallback_from, tiered.tab.account_pinned = "personal", "work", True
    assert tier_accounts.return_to_tier(tiered.tab.id) is True
    assert tiered.tab.moves_at_break is True
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == ("work", None)


def test_a_fork_takes_the_mark_with_it(tiered):
    from backend.routes import sessions as sessions_mod  # noqa: PLC0415
    tiered.on("personal")
    tiered.save("work")
    fork = run(sessions_mod.open_fork(tiered.tab.id, None, start=False))
    assert sessions_meta[fork.id].moves_at_break is True


# --- a tab that keeps answering ---

@pytest.mark.parametrize("runs_on, to, name", [("work", "personal", "Personal"), ("personal", "work", "Work")])
def test_a_tab_that_keeps_answering_is_asked_once_at_the_second_look(tiered, runs_on, to, name, caplog):
    tiered.on(runs_on)
    tiered.save(to)
    tiered.blocked_by = ANSWERING
    _look()
    assert tiered.sent == []
    with caplog.at_level(logging.INFO):
        _look(3)
    [text] = _texts(tiered)
    assert text == envelope.setting_pause_envelope(runs_on, to, name)
    assert f"階層の口座の設定が変わったので、このタブを {name} の口座へ移します" in text
    assert "使用量" not in text
    assert tiered.tab.account_id == runs_on


def test_a_kept_tab_is_asked_with_the_reason_of_the_setting_not_of_the_usage(tiered):
    tiered.on("personal")
    tiered.save("work", only=True)
    tiered.blocked_by = ANSWERING
    _look()
    assert tiered.sent == []
    _look()
    assert _texts(tiered) == [envelope.setting_pause_envelope("personal", "work", "Work")]


def test_a_short_answer_between_two_looks_is_not_counted(tiered):
    tiered.save("personal")
    for blocked_by in (ANSWERING, ("processes_running",), ANSWERING):
        tiered.blocked_by = blocked_by
        _look()
    assert tiered.sent == []


@pytest.mark.parametrize("held_by", [
    "wakeup_scheduled", "cron_scheduled", "voice_call", "permission_open", "rolling_over"])
def test_a_tab_whose_answer_would_not_end_in_a_break_is_not_asked_and_moves_once_it_would(tiered, held_by):
    tiered.on("personal")
    tiered.save("work")
    tiered.blocked_by = ("turn_open", held_by)
    _look(3)
    assert tiered.sent == []
    tiered.blocked_by = ()
    assert _look() == [[tiered.tab.id]] and tiered.sent == []


@pytest.mark.parametrize("runs_on, to, rows", [
    ("work", "personal", [usage_row("personal", five=97)]),
    ("personal", "work", [usage_row("work", five=97)]),
])
def test_a_tab_is_not_asked_to_move_to_an_account_at_its_line(tiered, monkeypatch, runs_on, to, rows):
    use_accounts(monkeypatch, accounts_with_fallback(personal_hold={"five_hour_at_pct": 95}))
    tiered.on(runs_on)
    tiered.save(to, only=True)
    tiered.rows = rows
    tiered.blocked_by = ANSWERING
    _look(3)
    assert tiered.sent == []
    tiered.blocked_by = ()
    assert _look() == [[tiered.tab.id]] and tiered.sent == []


def test_a_tab_that_was_asked_and_comes_to_a_break_is_moved_and_told_to_carry_on(tiered):
    tiered.on("personal")
    tiered.save("work")
    tiered.blocked_by = ANSWERING
    _look(2)
    tiered.blocked_by = ()
    assert _look() == [[tiered.tab.id]]
    assert _texts(tiered)[1] == envelope.carry_on_envelope("personal", "work", envelope.PAUSE)
    assert tiered.tab.pause_asked_at is None and tiered.tab.owes_carry_on is False


def test_the_carry_on_is_held_back_when_the_account_the_tab_moved_to_is_at_its_line(tiered, monkeypatch):
    use_accounts(monkeypatch, accounts_with_fallback(personal_hold={"five_hour_at_pct": 95}))
    tiered.save("personal")
    tiered.blocked_by = ANSWERING
    _look(2)
    tiered.rows = [usage_row("personal", five=97)]
    tiered.blocked_by = ()
    assert _look() == [[tiered.tab.id]]
    assert len(tiered.sent) == 1 and tiered.tab.owes_carry_on is True


def test_the_request_stays_and_the_hold_patrol_sends_nothing_before_the_move(tiered):
    tiered.save("personal")
    tiered.blocked_by = ANSWERING
    _look(3)
    assert tiered.tab.pause_asked_at is not None
    tiered.blocked_by = ()
    assert _carry_on_look(tiered) == [] and len(tiered.sent) == 1


@pytest.mark.parametrize("reason", ["setting", "line"])
def test_a_tab_that_ends_its_answer_without_coming_to_a_break_is_told_to_carry_on_and_not_asked_again(
        tiered, reason, caplog):
    if reason == "setting":
        tiered.save("personal")
    else:
        tiered.rows = [usage_row(five=100)]
    target = "personal"
    tiered.blocked_by = ANSWERING
    _look(2)
    assert len(_asks(tiered)) == 1
    tiered.blocked_by = ("processes_running",)
    _look()
    assert len(tiered.sent) == 1                                       # one look is not enough
    with caplog.at_level(logging.INFO):
        _look()
    assert _texts(tiered)[1:] == [continue_envelope("work", stopped=False)]
    assert tiered.tab.pause_asked_at is None and tiered.tab.owes_carry_on is False
    assert [r.getMessage() for r in caplog.records if "no break after its answer" in r.getMessage()] == [
        f"account fallback: no break after its answer, told to carry on session={tiered.tab.id} account=work"]
    tiered.blocked_by = ANSWERING
    _look(3)
    assert len(tiered.sent) == 2                                       # not asked again for the same move
    tiered.blocked_by = ()
    assert _look() == [[tiered.tab.id]] and tiered.tab.account_id == target


def test_a_tab_a_limit_stopped_that_still_runs_a_command_is_not_told_to_carry_on(tiered):
    tiered.rows = [usage_row(five=100)]
    tiered.blocked_by = ANSWERING
    _look()
    tiered.stopped()
    tiered.blocked_by = ("processes_running",)
    _look(3)
    assert len(tiered.sent) == 1 and tiered.tab.pause_asked_at is not None


def test_a_setting_taken_back_after_the_request_takes_the_request_off(tiered):
    tiered.save("personal")
    tiered.blocked_by = ANSWERING
    _look(2)
    tiered.save("work")
    _look()
    assert tiered.tab.pause_asked_at is None and tiered.tab.moves_at_break is False
    tiered.blocked_by = ()
    assert _carry_on_look(tiered) == [tiered.tab.id]
    assert _texts(tiered)[1:] == [continue_envelope("work", stopped=False)]


def test_a_sleeping_tab_forgets_the_mark_once_work_is_above_the_line_ahead(tiered, monkeypatch):
    use_accounts(monkeypatch, accounts_with_fallback(ahead_pct=5))
    tiered.on("personal")
    tiered.save("work")
    tiered.tab.sleep = SleepMark(claude_sid="OLD", record=str(tiered.src), slept_at=int(time.time()),
                                 account_id="personal")
    tiered.rows = [usage_row(five=92)]
    _look()
    assert tiered.tab.moves_at_break is False


# --- the setting changes while the patrol works on the tab ---

def test_a_setting_written_between_the_look_and_the_claim_is_kept(tiered, monkeypatch):
    tiered.on("personal")
    tiered.save("work")

    def written_meanwhile(_sid):
        tiered.save("personal")
        return False
    monkeypatch.setattr(unstarted, "is_unstarted_tab", written_meanwhile)
    assert _look() == [[]] and _pair(tiered) == ("personal", None) and tiered.events == []


def test_a_setting_written_while_the_tab_is_moved_is_applied_after_the_move(tiered, monkeypatch):
    tiered.on("personal")
    tiered.save("work")
    move = patrol.move_tab_account

    async def written_meanwhile(*args, **kwargs):
        assert tiered.save("personal").busy == 1
        monkeypatch.setattr(patrol, "move_tab_account", move)
        return await move(*args, **kwargs)
    monkeypatch.setattr(patrol, "move_tab_account", written_meanwhile)
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == ("work", None)
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == ("personal", None)


def test_a_tab_that_was_busy_when_the_setting_was_written_takes_it_at_the_next_look(tiered):
    tiered.on("personal")
    with claimed(tiered.tab.id):
        assert tiered.save("work").busy == 1
    assert _pair(tiered) == ("personal", None)
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == ("work", None)


# --- the three choices of the settings screen ---

def _choose(env, monkeypatch, only: str | None) -> None:
    """Choose for the tier as its card of the screen does: the row stays on work, and `only` names the account the tabs
    and their children are kept on (None = "default")."""
    row = {"label": "C", "parent": "work", "child": "work", "only": {"parent": only, "child": only} if only else {}}
    merged = {**config.get_config(), "tier_accounts": {"tiers": {MARK: row}}}

    def get_config() -> dict:
        return merged
    get_config.cache_clear = lambda: None
    monkeypatch.setattr(config, "get_config", get_config)
    tier_accounts.apply_to_tabs()


def _start_on(env, monkeypatch, runs_on: str, before: str | None) -> None:
    """The tab runs on `runs_on`, which is what the choice `before` gives it."""
    env.on(runs_on)
    _choose(env, monkeypatch, before)
    assert _pair(env) == (runs_on, None)


def _carried_on(env) -> bool:
    """Whether the tab resumes a record that holds its conversation from the beginning."""
    [record] = [path for folder in (env.work_dir, env.src.parent)
                for path in folder.glob(f"{env.tab.resume_session_id}.jsonl")]

    def ids(path):
        return [row["uuid"] for line in path.read_text().splitlines() if "uuid" in (row := json.loads(line))]
    return bool(ids(record)) and ids(record) == ids(env.src)[:len(ids(record))]


# (the account the tab runs on, the choice before, the choice made, the account it ends on)
CHOICES = [
    pytest.param("work", None, "personal", "personal", id="personal-only"),
    pytest.param("personal", "personal", "work", "work", id="work-only"),
    pytest.param("personal", "personal", None, "work", id="default"),
]


@pytest.mark.parametrize("runs_on, before, after, ends_on", CHOICES)
def test_a_sleeping_tab_sleeps_on_after_the_choice_and_wakes_on_the_account_chosen(
        tiered, monkeypatch, runs_on, before, after, ends_on):
    _start_on(tiered, monkeypatch, runs_on, before)
    tiered.tab.sleep = SleepMark(claude_sid="OLD", record=str(tiered.src), slept_at=int(time.time()),
                                 account_id=runs_on)
    _choose(tiered, monkeypatch, after)
    assert _look(2) == [[], []] and tiered.tab.sleep is not None and tiered.events == []
    assert run(patrol.move_before_wake(tiered.tab.id)) is True
    assert _pair(tiered) == (ends_on, None) and tiered.tab.moves_at_break is False
    assert _carried_on(tiered) and tiered.sent == []


@pytest.mark.parametrize("runs_on, before, after, ends_on", CHOICES)
def test_a_child_tab_moves_at_the_next_break_to_the_account_chosen(
        tiered, monkeypatch, isolated_state, runs_on, before, after, ends_on):
    opener = isolated_state.register_session(tiered.tab.agent_id, title="opener")      # in no tier: the table leaves it
    tiered.tab.child, tiered.tab.parent_id, tiered.tab.parent_home = True, opener.id, "work"
    _start_on(tiered, monkeypatch, runs_on, before)
    _choose(tiered, monkeypatch, after)
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == (ends_on, None)
    assert _carried_on(tiered) and tiered.sent == []


@pytest.mark.parametrize("answering", [False, True], ids=["quiet", "answering"])
def test_a_tab_chosen_to_be_on_the_personal_account_only_moves_there_at_its_break(tiered, monkeypatch, answering):
    _start_on(tiered, monkeypatch, "work", None)
    _choose(tiered, monkeypatch, "personal")
    if answering:
        tiered.blocked_by = ANSWERING
        assert _look(2) == [[], []]
        assert _texts(tiered) == [envelope.setting_pause_envelope("work", "personal", "Personal")]
        tiered.blocked_by = ()
    assert _look() == [[tiered.tab.id]] and _pair(tiered) == ("personal", None)
    assert _carried_on(tiered)
    assert _texts(tiered)[1:] == ([envelope.carry_on_envelope("work", "personal", envelope.PAUSE)] if answering else [])


# --- the judgement ---

def test_the_reason_a_tab_wants_to_be_elsewhere():
    from backend.account_fallback.fallback_settings import FallbackRule  # noqa: PLC0415
    rule = FallbackRule(from_account="work", to_account="personal", at_pct=95)
    facts = dict(current="personal", home="work", rule=rule, limited=False, near=False, target_over_line=False,
                 pinned=False, keep=False, marked=False)
    assert judgement.move_reason(**facts) is None
    assert judgement.move_reason(**{**facts, "marked": True}) is judgement.Reason.SETTING
    assert judgement.move_reason(**{**facts, "keep": True}) is judgement.Reason.SETTING
    assert judgement.move_reason(**{**facts, "marked": True, "near": True}) is None
    assert judgement.move_reason(**{**facts, "marked": True, "target_over_line": True}) is judgement.Reason.LINE
    assert judgement.move_reason(**{**facts, "keep": True, "pinned": True}) is None
    at_line = dict(facts, current="work", limited=True, near=True)
    assert judgement.move_reason(**at_line) is judgement.Reason.LINE


def test_the_break_is_read_with_every_condition(monkeypatch):
    import backend.account_fallback.fallback_sensors as sensors  # noqa: PLC0415
    from backend.sleep.sleep_judgement import SleepFacts  # noqa: PLC0415
    asked: list[bool] = []

    def gather(_sid, _minutes, by_hand=False, stopped_by_limit=False, *, read_all=False, pane_look=None):
        asked.append(read_all)
        return SleepFacts(claude_running=True)
    monkeypatch.setattr(sensors, "gather", gather)
    monkeypatch.setattr(sensors.jsonl_watcher, "get_jsonl_for", lambda _sid: None)
    assert sensors.read_tab_break("ses_x") == TabBreak(None, ())
    assert asked == [True]
