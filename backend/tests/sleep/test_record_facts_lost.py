"""What the rows of a record say to the carrying on of a tab that lost its claude in the middle of its work
(`sleep/record_facts.py`, `sleep/background_tasks.py`): whether the last turn was answered to its end, and the tasks
left in the background with no end. The rows have the shapes claude code writes; their words are made up."""
from __future__ import annotations

from datetime import datetime

import pytest

from backend.cache_warm.warm_envelope import warm_envelope
from backend.jsonl.jsonl_predicates import (
    AGENT_MESSAGE_OPENING,
    CLIENT_NOTICE_OPENING,
    TAB_OPEN_OPENING,
    client_envelope,
)
from backend.sleep.record_facts import RecordFacts, fold_row
from backend.tests.limit_samples import limit_notice_row, limit_stop_row

T0 = "2026-11-30T05:00:00+00:00"
T1 = "2026-11-30T05:30:00+00:00"


def _at(stamp: str) -> float:
    return datetime.fromisoformat(stamp).timestamp()


def _fold(*rows: object) -> RecordFacts:
    facts = RecordFacts()
    for row in rows:
        fold_row(facts, row)
    return facts


def _prompt(text: str = "go on", **extra) -> dict:
    return {"type": "user", "origin": {"kind": "human"}, "message": {"content": text}, **extra}


def _answer(stop: str | None = "end_turn", text: str = "done") -> dict:
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}], "stop_reason": stop}}


def _call(name: str, call_id: str = "toolu_1", **tool_input) -> dict:
    return {"type": "assistant", "message": {"stop_reason": "tool_use", "content": [
        {"type": "tool_use", "id": call_id, "name": name, "input": tool_input}]}}


def _result(call_id: str = "toolu_1", outcome: dict | str | None = None, stamp: str = T0) -> dict:
    row = {"type": "user", "timestamp": stamp,
           "message": {"content": [{"type": "tool_result", "tool_use_id": call_id, "content": "ok"}]}}
    if outcome is not None:
        row["toolUseResult"] = outcome
    return row


def _interrupt(tail: str = "") -> dict:
    return {"type": "user", "message": {"content": [{"type": "text", "text": f"[Request interrupted by user{tail}]"}]}}


def _error_row(error: str) -> dict:
    return {"type": "assistant", "isApiErrorMessage": True, "error": error,
            "message": {"model": "<synthetic>", "stop_reason": "stop_sequence",
                        "content": [{"type": "text", "text": "API Error"}]}}


def _resumed_answer() -> dict:
    return {"type": "assistant", "message": {"model": "<synthetic>", "stop_reason": "stop_sequence",
                                             "content": [{"type": "text", "text": "No response requested."}]}}


def _command(name: str) -> dict:
    return {"type": "user", "message": {"content": f"<command-name>/{name}</command-name>\n"
                                                   f"<command-message>{name}</command-message>"}}


def _queued(mode: str, prompt: str, origin: str = "human") -> dict:
    return {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": mode,
                                                  "origin": {"kind": origin}, "prompt": prompt}}


def _notice(*ids: str, status: str | None = "completed", event: str | None = None) -> str:
    lines = [f"<task-id>{task}</task-id>" for task in ids]
    if status is not None:
        lines.append(f"<status>{status}</status>")
    lines.append("<summary>a made up task</summary>")
    if event is not None:
        lines.append(f"<event>{event}</event>")
    return "\n".join(["<task-notification>", *lines, "</task-notification>"])


def _notice_prompt(text: str) -> dict:
    return {"type": "user", "origin": {"kind": "task-notification"}, "message": {"content": text}}


def _notice_queued(text: str) -> dict:
    return {"type": "queue-operation", "operation": "enqueue", "content": text}


def _notice_attached(text: str) -> dict:
    return {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "task-notification",
                                                  "prompt": text}}


def _bash(task: str, call_id: str = "toolu_1", command: str = "sleep 600\necho done") -> list[dict]:
    return [_call("Bash", call_id, command=command, run_in_background=True),
            _result(call_id, {"stdout": "", "stderr": "", "backgroundTaskId": task})]


def _monitor(task: str) -> list[dict]:
    return [_call("Monitor", command="tail -f app.log", description="watch the log"),
            _result(outcome={"taskId": task, "timeoutMs": 900_000, "persistent": False})]


def _agent(task: str) -> list[dict]:
    return [_call("Agent", description="read the plan", prompt="made up", run_in_background=True),
            _result(outcome={"isAsync": True, "status": "async_launched", "agentId": task,
                             "description": "read the plan"})]


def _open(*rows: dict) -> list[str]:
    return [task.id for task in _fold(*rows).background_open]


# --- the last turn ---

@pytest.mark.parametrize("rows", [
    pytest.param([_prompt()], id="a prompt"),
    pytest.param([_prompt(), _call("Read")], id="a tool call"),
    pytest.param([_prompt(), _call("Read"), _result()], id="a tool result"),
    pytest.param([_prompt(), _answer(None)], id="an answer still being written"),
    pytest.param([_prompt(), _answer("max_tokens")], id="an answer cut at its length"),
    pytest.param([_queued("prompt", "and this")], id="a prompt queued while it worked"),
    pytest.param([_answer(), _notice_prompt(_notice("b1"))], id="a notice that starts a turn"),
    pytest.param([_answer(), _queued("task-notification", _notice("b1"), "task-notification")], id="a notice handed in"),
    pytest.param([_prompt(), _call("Read"), _result(), _resumed_answer()], id="opened again, nothing answered"),
])
def test_a_turn_not_answered_to_its_end_is_open(rows):
    assert _fold(*rows).turn_open is True


@pytest.mark.parametrize("rows", [
    pytest.param([_prompt(), _answer()], id="answered"),
    pytest.param([_prompt(), _interrupt()], id="interrupted"),
    pytest.param([_prompt(), _call("Bash"), _result(), _interrupt(" for tool use")], id="interrupted at a tool"),
    pytest.param([_prompt(), _command("exit")], id="/exit"),
    pytest.param([_prompt(), _command("quit")], id="/quit"),
    pytest.param([_prompt(), limit_stop_row("l1", None)], id="a usage limit"),
    pytest.param([_prompt(), limit_notice_row("n1", None)], id="claude code's notice of a limit"),
    pytest.param([_prompt(), _error_row("server_error")], id="a passing API error"),
    pytest.param([_prompt(), _error_row("authentication_failed")], id="a blocking API error"),
])
def test_a_turn_that_ended_is_not_open(rows):
    assert _fold(*rows).turn_open is False


@pytest.mark.parametrize("row", [
    pytest.param(_prompt("The session is summed up here", isCompactSummary=True), id="the summary of a compaction"),
    pytest.param(_prompt("a caveat", isMeta=True), id="a hidden row"),
    pytest.param(_command("compact"), id="another command"),
    pytest.param(_prompt("<local-command-stdout>ok</local-command-stdout>"), id="a command's output"),
    pytest.param(_prompt("<bash-input>ls</bash-input>"), id="a command run with !"),
    pytest.param({"type": "system", "subtype": "compact_boundary"}, id="the mark of a compaction"),
])
def test_a_row_that_neither_starts_nor_ends_a_turn_leaves_it_as_it_was(row):
    assert _fold(_prompt(), _call("Read"), _result(), row).turn_open is True
    assert _fold(_prompt(), _answer(), row).turn_open is False


def test_the_turn_of_a_warm_is_not_work_to_carry_on():
    warm = _prompt(warm_envelope(1, 3))
    assert _fold(_prompt(), _answer(), warm).turn_open is False
    assert _fold(_prompt(), _answer(), warm, _call("Bash")).turn_open is True      # a warm that broke is work


# --- the tasks left in the background ---

def test_a_command_left_in_the_background_is_named_with_what_it_runs():
    task, = _fold(*_bash("b1"), _answer()).background_open
    assert (task.id, task.kind, task.what, task.at) == ("b1", "bash", "sleep 600", _at(T0))


def test_a_command_claude_code_moved_to_the_background_counts_too():
    rows = [_call("Bash", command="task test"), _result(outcome={"backgroundTaskId": "b1", "timedOutAfterMs": 1})]
    assert _open(*rows) == ["b1"]


def test_a_monitor_and_a_sub_agent_count():
    monitor, = _fold(*_monitor("m1")).background_open
    agent, = _fold(*_agent("a1")).background_open
    assert (monitor.kind, monitor.what) == ("monitor", "tail -f app.log")
    assert (agent.kind, agent.what) == ("agent", "read the plan")


def test_each_of_two_calls_made_at_once_keeps_its_own_words():
    rows = [_call("Bash", "toolu_1", command="first"), _call("Bash", "toolu_2", command="second"),
            _result("toolu_2", {"backgroundTaskId": "b2"}), _result("toolu_1", {"backgroundTaskId": "b1"})]
    facts = _fold(*rows)
    assert [(task.id, task.what) for task in facts.background_open] == [("b2", "second"), ("b1", "first")]
    assert facts.starting == ()


@pytest.mark.parametrize("rows", [
    pytest.param([_call("Bash"), _result(outcome={"stdout": "ok", "stderr": ""})], id="a command in the foreground"),
    pytest.param([_call("Agent"), _result(outcome={"status": "completed", "agentId": "a1"})], id="an agent waited for"),
    pytest.param([_call("Bash"), _result(outcome="Error: no")], id="a failed call"),
    pytest.param([{**row, "isSidechain": True} for row in _bash("b1")], id="a sub-agent's own command"),
])
def test_what_is_not_left_in_the_background_is_not_a_task(rows):
    assert _open(*rows) == []


@pytest.mark.parametrize("carrier", [_notice_prompt, _notice_queued, _notice_attached])
@pytest.mark.parametrize("status", ["completed", "failed", "killed", "stopped"])
def test_a_notice_with_a_status_ends_the_task(carrier, status):
    assert _open(*_bash("b1"), carrier(_notice("b1", status=status))) == []


def test_one_notice_ends_every_task_it_names():
    rows = [*_bash("b1", "toolu_1"), *_bash("b2", "toolu_2"), *_bash("b3", "toolu_3")]
    stopped = _notice("b1", "b2", "__orphan_summary__:shell", status="stopped")
    assert _open(*rows, _notice_queued(stopped)) == ["b3"]


def test_a_monitor_s_event_leaves_it_running_and_running_out_of_time_ends_it():
    event = _notice("m1", status=None, event="a line of the log")
    expired = _notice("m1", status=None,
                      event="[Monitor expired after 30m with no events delivered. Re-arm it if you still need it.]")
    assert _open(*_monitor("m1"), _notice_queued(event)) == ["m1"]
    assert _open(*_monitor("m1"), _notice_queued(event), _notice_queued(expired)) == []


@pytest.mark.parametrize("outcome", [
    pytest.param({"task_id": "b1", "task_type": "local_bash", "message": "stopped"}, id="TaskStop"),
    pytest.param({"shell_id": "b1", "message": "killed"}, id="KillShell"),
    pytest.param({"retrieval_status": "success", "task": {"task_id": "b1", "status": "completed"}}, id="TaskOutput"),
])
def test_a_call_that_stops_a_task_or_finds_it_over_ends_it(outcome):
    assert _open(*_bash("b1"), _call("TaskStop", "toolu_9"), _result("toolu_9", outcome)) == []


def test_reading_a_task_that_still_runs_leaves_it():
    outcome = {"retrieval_status": "not_ready", "task": {"task_id": "b1", "status": "running"}}
    assert _open(*_bash("b1"), _call("TaskOutput", "toolu_9"), _result("toolu_9", outcome)) == ["b1"]


@pytest.mark.parametrize("row", [
    pytest.param(_prompt(f"look at this: {_notice('b1')}"), id="a person quoting one"),
    pytest.param(_prompt(_notice("b1")), id="a person pasting one"),
    pytest.param(_result("toolu_9", {"stdout": _notice("b1")}), id="a tool that printed one"),
    pytest.param(_notice_queued(f"Message from another session:\n{_notice('b1')}"), id="a message holding one"),
    pytest.param({"type": "queue-operation", "operation": "remove", "content": _notice("b1")}, id="a removal"),
])
def test_a_notice_quoted_elsewhere_ends_nothing(row):
    assert _open(*_bash("b1"), row) == ["b1"]


def test_the_tasks_of_a_claude_that_ended_are_not_running_under_the_next():
    facts = _fold(*_bash("b1"))
    assert [task.id for task in facts.without_ended(_at(T1), _at(T0) - 1).background_open] == ["b1"]
    assert facts.without_ended(_at(T1), _at(T1)).background_open == ()
    assert [task.id for task in facts.without_ended(_at(T1), 0.0).background_open] == ["b1"]   # start unknown


# --- what claude code writes when it opens a cut conversation again ---

def _left_behind() -> str:
    return _notice("b1", "__orphan_summary__:shell", status="stopped")


@pytest.mark.parametrize("carrier", [_notice_prompt, _notice_queued, _notice_attached])
def test_the_notice_of_the_tasks_left_behind_opens_no_turn(carrier):
    facts = _fold(_prompt(), *_bash("b1"), _answer(), carrier(_left_behind()))
    assert facts.turn_open is False
    assert facts.background_open == ()


def test_a_turn_ends_at_the_time_claude_code_took_for_it():
    took = {"type": "system", "subtype": "turn_duration", "durationMs": 10}
    assert _fold(_prompt(), _answer(None), took).turn_open is False
    assert _fold(_prompt(), took, _prompt("next")).turn_open is True


def test_an_end_of_turn_with_thinking_only_does_not_end_it():
    thinking = {"type": "assistant", "message": {"stop_reason": "end_turn",
                                                 "content": [{"type": "thinking", "thinking": ""}]}}
    assert _fold(_prompt(), thinking).turn_open is True
    assert _fold(_prompt(), thinking, _answer()).turn_open is False


# --- the bookings not delivered yet ---

def _wakeup(**tool_input) -> list[dict]:
    return [{**_call("ScheduleWakeup", **({"delaySeconds": 60, "prompt": "look again"} | tool_input)),
             "timestamp": T0}, _result()]


def _fire(task: str = "w1", kind: str | None = "loop") -> dict:
    row = {"type": "system", "subtype": "scheduled_task_fire", "taskId": task, "content": "made up"}
    return row if kind is None else {**row, "cronKind": kind}


def _cron(recurring: bool) -> list[dict]:
    created = {"type": "user", "message": {"content": [{
        "type": "tool_result", "tool_use_id": "toolu_1", "content": "Scheduled one-shot task c1"}]}}
    return [_call("CronCreate", cron="0 3 * * *", recurring=recurring), created]


def test_a_wakeup_past_its_time_is_still_owed_until_it_is_delivered():
    facts = _fold(*_wakeup(), _answer())
    later = facts.without_ended(_at(T1), 0.0)
    assert later.wakeup_pending is False                 # over by its time, as the sleep reads it
    assert later.wakeup_owed.booked_at == _at(T0)


@pytest.mark.parametrize("after", [
    pytest.param([_notice_prompt(_notice("b9")), _answer()], id="a notice"),
    pytest.param([_prompt(), _answer()], id="a person's words"),
])
def test_another_prompt_does_not_deliver_a_wakeup(after):
    assert _fold(*_wakeup(), _answer(), *after).wakeup_owed is not None


def test_a_wakeup_is_no_longer_owed_once_it_fired_or_was_stopped():
    assert _fold(*_wakeup(), _fire()).wakeup_owed is None
    assert _fold(*_wakeup(), _fire(kind=None)).wakeup_owed is None          # a fire that is no cron job's
    assert _fold(*_wakeup(), *_wakeup(stop=True)).wakeup_owed is None


def test_a_one_shot_cron_job_is_gone_once_it_fired_and_a_recurring_one_stays():
    assert _fold(*_cron(recurring=False), _fire("c1", kind=None)).cron_open == 0
    assert _fold(*_cron(recurring=True), _fire("c1", kind=None)).cron_open == 1
    assert _fold(*_wakeup(), *_cron(recurring=False), _fire("c1", kind=None)).wakeup_owed is not None


# --- the last row of what was said ---

def _named(uuid: str, row: dict) -> dict:
    return {**row, "uuid": uuid, "timestamp": T0}


@pytest.mark.parametrize("added", [
    pytest.param(_prompt("Continue from where you left off.", isMeta=True), id="claude code's hidden prompt"),
    pytest.param(_resumed_answer(), id="claude code's own answer"),
    pytest.param(_error_row("server_error"), id="an error row"),
    pytest.param(_notice_prompt(_left_behind()), id="the tasks left behind"),
    pytest.param(_prompt(client_envelope(CLIENT_NOTICE_OPENING, "lost-resume", "made up")), id="the client's notice"),
    pytest.param(_prompt(client_envelope(TAB_OPEN_OPENING, "tab-open", "made up")), id="the client opening a tab"),
    pytest.param({"type": "system", "subtype": "turn_duration"}, id="a system row"),
])
def test_opening_a_stopped_conversation_again_does_not_move_its_last_row(added):
    facts = _fold(_named("u1", _prompt()), _named("a1", _call("Read")), _named("z9", added))
    assert (facts.last_said.uuid, facts.last_said.at) == ("a1", _at(T0))


@pytest.mark.parametrize("row", [
    pytest.param(_prompt(), id="a prompt"),
    pytest.param(_answer(), id="an answer"),
    pytest.param(_result(), id="a tool's result"),
    pytest.param(_queued("prompt", "and this"), id="a prompt queued while it worked"),
    pytest.param(_prompt(f"{AGENT_MESSAGE_OPENING}\nmade up"), id="a message of another tab"),
])
def test_what_is_said_moves_the_last_row(row):
    assert _fold(_named("u1", _prompt()), _named("n2", row)).last_said.uuid == "n2"
