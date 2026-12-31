"""What a conversation record says about the work claude left running in the background: a command of the Bash tool, a
Monitor, a sub-agent. A task starts with the result of the tool call that made it and ends with the first of: a notice
of Claude Code that gives it a status (it finished, failed, was killed, or was stopped, which is what a claude started
again writes for the tasks of the process before it, many in one notice), the event that says a Monitor ran out of time,
a call that stopped it, or a read of its output that found it over. Any other notice with no status is an event of a
running Monitor. Pure: it reads one row at a time; `record_facts.py` keeps
what the rows leave behind.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from backend.jsonl.jsonl_predicates import blocks_text

BASH = "bash"
MONITOR = "monitor"
AGENT = "agent"

# The tools whose call may leave a task in the background. A Bash call that asked for no background can be moved there
# too (by claude code when it runs long, or by the operator), so every call of these is remembered until its result.
_STARTING_TOOLS = frozenset({"Bash", "Monitor", "Agent", "Task"})
# How much of a task's command is kept (= enough to tell which command it was).
WHAT_HEAD = 160
# The statuses a read of a task's output gives a task that is over.
_OVER_STATUSES = frozenset({"completed", "failed", "killed", "stopped"})
NOTIFICATION_ORIGIN = "task-notification"
_NOTICE_OPENING = "<task-notification>"
_NOTICE_RE = re.compile(r"<task-notification>(.*?)</task-notification>", re.S)
_TASK_ID_RE = re.compile(r"<task-id>([^<]+)</task-id>")
_STATUS_RE = re.compile(r"<status>[^<]+</status>")
# The status of the notice a claude started again writes for the tasks of the process before it.
_LEFT_BEHIND = "<status>stopped</status>"
# The event of a Monitor that ran out of time: it has no status, and no other notice follows it.
_EXPIRED_RE = re.compile(r"<event>\[Monitor expired after\b")


@dataclass(frozen=True)
class BackgroundTask:
    """A task left running in the background.

    id:   the id claude code gave it (what its notices name)
    kind: `BASH` / `MONITOR` / `AGENT`
    what: the head of the first line of its command (of a sub-agent: what it was asked, in short), "" when unknown
    at:   the time (unix seconds) of the row that started it, None when that row has none
    """
    id: str
    kind: str
    what: str
    at: float | None


@dataclass(frozen=True)
class StartingCall:
    """A tool call with no result yet that may leave a task in the background: its id and what it runs."""
    call_id: str
    what: str


def starting_calls(calls: list[dict]) -> tuple[StartingCall, ...]:
    """The calls among `calls` (the `tool_use` blocks of a row) that may leave a task in the background."""
    return tuple(StartingCall(str(call.get("id") or ""), _what_of(call.get("input")))
                 for call in calls if call.get("name") in _STARTING_TOOLS)


def _what_of(tool_input: object) -> str:
    """The head of the command of a call, else of its description."""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    words = str(tool_input.get("command") or tool_input.get("description") or "").strip().splitlines()
    return words[0][:WHAT_HEAD] if words else ""


def result_ids(row: dict) -> tuple[str, ...]:
    """The ids of the tool calls a user row gives the results of."""
    content = (row.get("message") or {}).get("content")
    if not isinstance(content, list):
        return ()
    return tuple(str(block.get("tool_use_id") or "") for block in content
                 if isinstance(block, dict) and block.get("type") == "tool_result")


def started_task(row: dict, calls: tuple[StartingCall, ...], at: float | None) -> BackgroundTask | None:
    """The task the result in `row` says was left in the background, None for any other row. `calls` are the starting
    calls with no result yet."""
    result = row.get("toolUseResult")
    if not isinstance(result, dict):
        return None
    if result.get("backgroundTaskId"):
        kind, task_id = BASH, result["backgroundTaskId"]
    elif result.get("taskId") and "timeoutMs" in result:
        kind, task_id = MONITOR, result["taskId"]
    elif result.get("isAsync") is True and result.get("agentId"):
        kind, task_id = AGENT, result["agentId"]
    else:
        return None
    ids = result_ids(row)
    what = next((call.what for call in calls if call.call_id in ids), "")
    return BackgroundTask(id=str(task_id), kind=kind, what=what, at=at)


def ended_ids(row: dict) -> tuple[str, ...]:
    """The ids of the tasks `row` says are over: by a notice with a status or of a Monitor out of time, a call that
    stopped one, or a read of one's output. A notice quoted in any other row (a prompt, a message of another tab, a tool's output) is not one."""
    result = row.get("toolUseResult")
    if isinstance(result, dict):
        return _ended_by_result(result)
    text = _notice_text(row)
    if not text.lstrip().startswith(_NOTICE_OPENING):
        return ()
    return tuple(task_id for notice in _NOTICE_RE.findall(text) if _STATUS_RE.search(notice) or _EXPIRED_RE.search(notice)
                 for task_id in _TASK_ID_RE.findall(notice))


def _ended_by_result(result: dict) -> tuple[str, ...]:
    """The ids a tool's result says are over: `TaskStop` names the task and its type (`KillShell` the shell), and
    `TaskOutput` gives the status of the task it read."""
    if result.get("task_id") and "task_type" in result:
        return (str(result["task_id"]),)
    if result.get("shell_id"):
        return (str(result["shell_id"]),)
    task = result.get("task")
    if isinstance(task, dict) and task.get("status") in _OVER_STATUSES and task.get("task_id"):
        return (str(task["task_id"]),)
    return ()


def says_only_left_behind(row: dict) -> bool:
    """Whether `row` holds nothing but the notice of tasks the process before left behind. Claude code writes it when a
    conversation is opened again: it ends those tasks and gives claude no work."""
    notices = _NOTICE_RE.findall(_notice_text(row))
    return bool(notices) and all(_LEFT_BEHIND in notice for notice in notices)


def _notice_text(row: dict) -> str:
    """The words of a row claude code writes a notice in: the queue of its notices, the prompt a notice starts, or one
    handed to claude while it worked. "" for any other row."""
    kind = row.get("type")
    if kind == "queue-operation":
        content = row.get("content")
        return content if row.get("operation") == "enqueue" and isinstance(content, str) else ""
    if kind == "user":
        origin = row.get("origin")
        if isinstance(origin, dict) and origin.get("kind") == NOTIFICATION_ORIGIN:
            return blocks_text((row.get("message") or {}).get("content"))
        return ""
    if kind == "attachment":
        queued = row.get("attachment")
        if isinstance(queued, dict) and queued.get("commandMode") == NOTIFICATION_ORIGIN:
            return blocks_text(queued.get("prompt"))
    return ""
