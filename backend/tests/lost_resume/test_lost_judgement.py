"""What the client does about a tab whose claude went away in the middle of its work (`lost_resume/lost_judgement.py`):
one example for each row of the tables of finding and of delivering, and the order the tabs are started in."""
from __future__ import annotations

from dataclasses import replace

import pytest

from backend._common.lost_mark import LostMark, LostTask
from backend.lost_resume import lost_judgement as j
from backend.sleep.background_tasks import BackgroundTask
from backend.sleep.bookings import CronJob, Wakeup
from backend.sleep.record_facts import ErrorStop, LimitStop, RecordFacts, SaidRow

NOW = 1_000_000.0
LAST = SaidRow(uuid="a1", at=NOW - 60)
DONE = RecordFacts(last_said=LAST)                      # the conversation is at a break
OPEN = RecordFacts(last_said=LAST, turn_open=True)
TASK = BackgroundTask(id="b1", kind="bash", what="task test", at=NOW - 100)


def _error(error: str = "server_error") -> ErrorStop:
    return ErrorStop(uuid="e1", at=NOW - 30, error=error, cause="", words="")


def _sighting(**over) -> j.Sighting:
    return j.Sighting(**{"claude": j.ABSENT, "facts": OPEN, **over})


# --- finding ---

@pytest.mark.parametrize("over", [
    pytest.param({"claude": j.PRESENT}, id="a claude runs"),
    pytest.param({"claude": j.UNKNOWN}, id="tmux did not answer"),
    pytest.param({"claude": j.STARTING}, id="a claude is starting"),
    pytest.param({"shell_busy": True}, id="a command in the shell"),
    pytest.param({"new_conversation": True}, id="restarted by the operator"),
    pytest.param({"asleep": True}, id="asleep"),
    pytest.param({"held": True}, id="stopped at a line"),
    pytest.param({"launch_owed": True}, id="owed a claude by a move"),
    pytest.param({"takes_asks": True}, id="asked by a program"),
    pytest.param({"facts": None}, id="no conversation to reopen"),
    pytest.param({"child": True, "memo_state": "完了"}, id="a child that reported"),
    pytest.param({"child": True, "memo_state": "詰まり"}, id="a child that said it is stuck"),
    pytest.param({"child": True, "memo_state": "作業中", "parent_known": False}, id="a child whose parent is closed"),
    pytest.param({"facts": replace(OPEN, stopped_by_hand=True)}, id="ended by the operator"),
    pytest.param({"facts": replace(DONE, blocked_stop=_error("authentication_failed"))}, id="a lapsed login"),
    pytest.param({"facts": replace(OPEN, last_said=None)}, id="nothing said"),
    pytest.param({"facts": replace(OPEN, last_said=SaidRow("a1", NOW - j.MAX_AGE_SEC - 1))}, id="a day old"),
    pytest.param({"child": True, "memo_state": "作業中", "parent_told": True, "facts": DONE}, id="parent told, idle"),
    pytest.param({"child": True, "memo_state": "作業中", "parent_told": True,
                  "facts": replace(DONE, error_stop=_error())}, id="parent told, error"),
    pytest.param({"facts": DONE}, id="a tab at a break"),
])
def test_a_tab_that_is_not_to_be_carried_on_is_left(over):
    assert j.find(_sighting(**over), None, NOW) == j.NOTHING


@pytest.mark.parametrize("over", [
    pytest.param({}, id="a turn not answered"),
    pytest.param({"facts": replace(DONE, background_open=(TASK,))}, id="a task in the background"),
    pytest.param({"facts": replace(DONE, wakeup_owed=Wakeup(NOW - 900, 60.0))}, id="a wake-up past its time"),
    pytest.param({"facts": replace(DONE, cron_open=1)}, id="a cron job"),
    pytest.param({"facts": replace(DONE, error_stop=_error())}, id="a passing API error"),
    pytest.param({"facts": replace(DONE, blocked_stop=_error("billing_error"))}, id="another API error"),
    pytest.param({"facts": replace(DONE, limit_stop=LimitStop("l1", NOW - 30))}, id="a usage limit"),
    pytest.param({"facts": DONE, "owes_carry_on": True}, id="owed a message to carry on"),
    pytest.param({"facts": DONE, "asked_to_stop": True}, id="asked to come to a break"),
    pytest.param({"facts": DONE, "child": True, "memo_state": "作業中"}, id="a working child at a break"),
    pytest.param({"child": True, "memo_state": "作業中", "parent_told": True}, id="parent told, then a turn began"),
])
def test_a_tab_cut_off_in_its_work_is_marked(over):
    assert j.find(_sighting(**over), None, NOW) == j.MARK


def test_a_stop_given_up_on_is_not_found_again():
    assert j.find(_sighting(), "a1", NOW) == j.NOTHING


def test_a_first_message_never_sent_starts_the_new_conversation_on_the_second_look():
    owed = _sighting(owes_new_message=True, new_conversation=True)
    assert j.find(owed, None, NOW) == j.NOTHING
    assert j.find(replace(owed, absent_before=True), None, NOW) == j.START_NEW
    assert j.find(replace(owed, absent_before=True, gated=True), None, NOW) == j.NOTHING      # waits for its account


def test_the_mark_keeps_what_was_lost():
    facts = replace(OPEN, background_open=(TASK,), wakeup_owed=Wakeup(NOW, 60.0),
                    cron_jobs=(CronJob("c", "0 3 * * *", False, NOW, 1),), cron_open=1)
    mark = j.mark_of("sid", facts, NOW)
    assert (mark.claude_sid, mark.stop, mark.stopped_at, mark.found_at) == ("sid", "a1", LAST.at, NOW)
    assert mark.tasks == (LostTask("b1", "bash", "task test"),)
    assert mark.bookings[0].startswith("ScheduleWakeup ") and mark.bookings[1] == "cron 0 3 * * * (1 回)"


# --- a new conversation still to be opened ---

def _owing(**over) -> j.Sighting:
    return _sighting(**{"owes_new_message": True, "absent_before": True, "facts": None, **over})


@pytest.mark.parametrize("over, answer", [
    pytest.param({}, j.START_NEW, id="never tried"),
    pytest.param({"absent_before": False}, j.NOTHING, id="first look without a claude"),
    pytest.param({"new_tries": 1, "new_first_tried_at": NOW - 200, "new_tried_at": NOW - j.UNTAKEN_SEC}, j.START_NEW,
                 id="tried three minutes ago"),
    pytest.param({"new_tries": 1, "new_first_tried_at": NOW - 10, "new_tried_at": NOW - 10}, j.NOTHING,
                 id="tried a moment ago"),
    pytest.param({"new_tries": 3, "new_first_tried_at": NOW - 900, "new_tried_at": NOW - 10}, j.NOTHING,
                 id="the last try still on its way"),
    pytest.param({"new_tries": 3, "new_first_tried_at": NOW - 900, "new_tried_at": NOW - j.UNTAKEN_SEC},
                 "give_up_new", id="tried three times"),
    pytest.param({"new_tries": 1, "new_first_tried_at": NOW - j.GIVE_UP_SEC, "new_tried_at": NOW - 10}, "give_up_new",
                 id="a day since the first try"),
    pytest.param({"new_tries": 3, "new_first_tried_at": NOW - 900, "new_tried_at": NOW - 900, "new_gave_up": True},
                 j.NOTHING, id="given up on"),
    pytest.param({"shell_busy": True}, j.NOTHING, id="a command in the shell"),
])
def test_what_is_done_with_a_new_conversation_still_to_be_opened(over, answer):
    assert j.find(_owing(**over), None, NOW) == answer


# --- delivering ---

MARK = LostMark(claude_sid="sid", stop="a1", stopped_at=NOW - 600, found_at=NOW - 500)


def _delivery(**over) -> j.Delivery:
    return j.Delivery(**{"claude": j.ABSENT, "claude_sid": "sid", "facts": OPEN, **over})


@pytest.mark.parametrize("over, mark, answer", [
    pytest.param({"facts": replace(OPEN, told_of_stop="a1", last_said=SaidRow("a2", NOW))}, MARK, j.DELIVERED,
                 id="the message is in the record and was answered"),
    pytest.param({"facts": replace(OPEN, told_of_stop="a1")}, replace(MARK, sent_at=NOW - j.UNTAKEN_SEC, sent_count=1),
                 j.WAKE, id="gone again before it answered"),
    pytest.param({"claude_sid": "other"}, MARK, j.DROP, id="the conversation was replaced"),
    pytest.param({"facts": replace(DONE, stopped_by_hand=True)}, MARK, j.DROP, id="ended by the operator since"),
    pytest.param({"reported": True}, MARK, j.DROP, id="the child reported"),
    pytest.param({"claude": j.PRESENT, "claude_started_at": NOW - 900}, MARK, j.DROP, id="it was there all along"),
    pytest.param({"claude": j.PRESENT, "claude_started_at": 0.0, "at_break": True}, MARK, j.SEND,
                 id="a start that cannot be read"),
    pytest.param({"found_this_look": True}, MARK, j.WAIT, id="found by this look"),
    pytest.param({}, replace(MARK, sent_at=NOW - 10, sent_count=1), j.WAIT, id="told a moment ago"),
    pytest.param({}, replace(MARK, sent_at=NOW - 10, sent_count=3), j.WAIT, id="the last message still on its way"),
    pytest.param({}, replace(MARK, sent_at=NOW - j.UNTAKEN_SEC, sent_count=3), j.GIVE_UP, id="told three times"),
    pytest.param({}, replace(MARK, found_at=NOW - j.GIVE_UP_SEC), j.GIVE_UP, id="a day since it was found"),
    pytest.param({"claude": j.UNKNOWN}, MARK, j.WAIT, id="tmux did not answer"),
    pytest.param({"claude": j.STARTING}, MARK, j.WAIT, id="starting"),
    pytest.param({"claude": j.PRESENT, "answering": True}, MARK, j.WAIT, id="answering"),
    pytest.param({"claude": j.PRESENT, "window_open": True}, MARK, j.WAIT, id="a window waits"),
    pytest.param({"shell_busy": True}, MARK, j.WAIT, id="a command in the shell"),
    pytest.param({"gated": True}, MARK, j.WAIT, id="both accounts at their line"),
    pytest.param({}, MARK, j.WAKE, id="no claude"),
    pytest.param({}, replace(MARK, sent_at=NOW - j.UNTAKEN_SEC, sent_count=2), j.WAKE, id="told twice, not taken"),
    pytest.param({"claude": j.PRESENT, "claude_started_at": NOW - 10, "at_break": True}, MARK, j.SEND,
                 id="woken by another message and at a break"),
    pytest.param({"claude": j.PRESENT, "claude_started_at": NOW - 10}, MARK, j.WAIT, id="not at a break"),
])
def test_what_is_done_with_a_marked_tab(over, mark, answer):
    assert j.deliver(_delivery(**over), mark, NOW) == answer


# --- the order the tabs are started in ---

def _waking(name: str, stopped_at: float, parent: str | None = None) -> j.Waking:
    return j.Waking(name, parent, stopped_at)


def _order(*tabs: j.Waking, **over) -> list[str]:
    return j.wake_order(tabs, **{"being_woken": 0, "parents_to_come": frozenset(), "short_of_memory": False, **over})


def test_tabs_start_before_children_and_the_newest_stop_first():
    order = _order(_waking("child", 9.0, "p"), _waking("old", 1.0), _waking("new", 5.0))
    assert order == ["new", "old", "child"]


def test_no_more_than_four_start_at_once():
    tabs = [_waking(f"t{n}", float(n)) for n in range(6)]
    assert _order(*tabs) == ["t5", "t4", "t3", "t2"]
    assert _order(*tabs, being_woken=3) == ["t5"]
    assert _order(*tabs, being_woken=5) == []


def test_a_child_comes_after_its_parent_that_is_not_up_yet():
    assert _order(_waking("child", 9.0, "p"), parents_to_come=frozenset({"p"})) == []


def test_a_tab_that_could_not_be_started_goes_behind_the_others_the_longest_ago_first():
    order = _order(replace(_waking("failed-last", 9.0), missed_at=20.0), _waking("child", 1.0, "p"),
                   replace(_waking("failed-first", 5.0), missed_at=10.0), _waking("tab", 2.0))
    assert order == ["tab", "child", "failed-first", "failed-last"]


def test_a_tab_answering_the_message_is_not_given_up():
    facts = replace(OPEN, told_of_stop="a1")
    mark = replace(MARK, sent_at=NOW - j.UNTAKEN_SEC, sent_count=j.SEND_LIMIT)
    assert j.deliver(_delivery(claude=j.PRESENT, facts=facts, answering=True), mark, NOW) == j.WAIT
    assert j.deliver(_delivery(claude=j.PRESENT, facts=facts), mark, NOW) == j.GIVE_UP


def test_a_machine_short_of_memory_starts_none():
    assert _order(_waking("a", 1.0), short_of_memory=True) == []
