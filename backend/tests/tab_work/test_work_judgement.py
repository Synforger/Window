"""What a tab does, judged from the facts read of it (`tab_work/work_judgement.py`)."""
from __future__ import annotations

import pytest

from backend.sleep import sleep_judgement as j
from backend.sleep.record_facts import RecordFacts
from backend.tab_work.work_judgement import COMMAND_COUNTS_SEC, WorkReading, WorkState, judge_work, local_tab_id

NOW = 1_800_000_000.0


def _facts(**over) -> j.SleepFacts:
    return j.SleepFacts(**{"claude_running": True, "record_found": True, "quiet_minutes": 90.0, **over})


def _command(age_sec: float | None) -> j.ProcessNode:
    started_at = None if age_sec is None else NOW - age_sec
    return j.ProcessNode(names=("zsh",), children=(j.ProcessNode(names=("sleep",), started_at=NOW),), started_at=started_at)


@pytest.mark.parametrize(("ages", "state"), [
    ((60.0,), WorkState.WORKING), ((COMMAND_COUNTS_SEC + 60.0,), WorkState.IDLE),
    ((COMMAND_COUNTS_SEC + 60.0, 60.0), WorkState.WORKING), ((None,), WorkState.WORKING), ((), WorkState.IDLE)])
def test_a_command_shows_the_tab_at_work_until_it_is_two_hours_old(ages, state):
    nodes = tuple(_command(age) for age in ages)
    facts = _facts(processes=nodes, foreign_processes=j.foreign_processes(nodes))
    assert judge_work(facts, 20, NOW).state is state
    # the sleep, the account move and the rollover keep counting it: ending the claude would end the command
    assert (j.PROCESSES_RUNNING in j.judge(facts, 20)) is bool(ages)


@pytest.mark.parametrize(("over", "state", "recent"), [
    ({"turn_open": True, "quiet_minutes": 0.0}, WorkState.WORKING, True),
    ({"record": RecordFacts(awaiting_tool_result=True)}, WorkState.WORKING, False),
    ({"record": RecordFacts(wakeup_pending=True)}, WorkState.WORKING, False),
    ({"record": RecordFacts(cron_open=1)}, WorkState.WORKING, False),
    ({"quiet_minutes": 19.0}, WorkState.IDLE, True),
    ({"quiet_minutes": 21.0}, WorkState.IDLE, False),
    ({"turn_open": True, "ends_in_limit_stop": True}, WorkState.IDLE, False),
    ({"claude_running": False}, WorkState.IDLE, False),
])
def test_a_tab_is_at_work_while_it_answers_waits_or_has_something_booked(over, state, recent):
    assert judge_work(_facts(**over), 20, NOW) == WorkReading(state, recent)


@pytest.mark.parametrize(("tab_id", "local"), [
    ("ses_0123456789ab", "ses_0123456789ab"), ("home:ses_0123456789ab", "ses_0123456789ab"),
    ("other:ses_0123456789ab", None), ("a-conversation-id", "a-conversation-id")])
def test_a_tab_named_with_another_machine_is_not_one_of_this_machine(tab_id, local):
    assert local_tab_id(tab_id, "home") == local
