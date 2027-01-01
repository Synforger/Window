"""Reads what the sleep judgement needs about a tab: its claude's process, the state of its turn, its conversation
record and the processes under it. Blocking (process table, files); callers on the event loop run it in a thread.

The facts are read cheapest first and the reading stops at the first condition that fails (`sleep_judgement.judge`),
so a tab that is plainly not ready costs a process lookup and nothing more.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import threading
import time
from pathlib import Path

import psutil

import backend.jsonl.jsonl_watcher as jsonl_watcher
import backend.rollover.rollover as rollover
from backend._common.state import is_session_on_call, sessions_meta, stream_states
from backend.permission_window import window_state
from backend.routes.overview import context_pct_of, is_busy
from backend.sleep.record_facts import RecordFacts, fold_row
from backend.sleep.sleep_judgement import ProcessNode, SleepFacts, foreign_processes, judge
from backend.terminal import input_ready
from backend.terminal.pane_look import PaneLook
from backend.terminal.pty_discover import look_for_claude

logger = logging.getLogger(__name__)

# A record is read in pieces of this size, so that a record of hundreds of megabytes never sits in memory whole.
READ_CHUNK_BYTES = 4 * 1024 * 1024
# How deep under a claude the processes are looked at, and how many in all (= a runaway tree never stalls the patrol).
PROCESS_DEPTH_MAX = 8
PROCESS_COUNT_MAX = 300
# Arguments of a process that can name the tool it runs (= `node /path/typescript-language-server --stdio`).
NAMED_ARGUMENTS = 3
# The argument that tells the file watch Claude Code keeps running, in the shell that wraps it as in git itself. Matched
# whole: a command of the Bash tool is one argument, so one that speaks of the watch is still work.
FILE_WATCH_ARGUMENT = "fsmonitor--daemon"

# When each tab last woke or had a conversation opened in it (unix seconds). The quiet time is measured from the latest
# of this, the start of the claude now running in the tab, and the newest row of its conversation: a tab that just
# woke, or whose operator just reopened an old conversation (= `/resume` inside a running claude), has done nothing
# yet, and measured by its old rows it would sleep again within a minute. This is kept in memory; the claude's start
# is the part that outlives a restart of the backend.
_woken_at: dict[str, float] = {}


def note_woken(session_id: str, at: float | None = None) -> None:
    """Record that the tab woke, or had a conversation opened in it, now (or at `at`): its quiet time starts over."""
    _woken_at[session_id] = time.time() if at is None else at


def claude_started_at(pid: int) -> float:
    """When the claude `pid` started (unix seconds), 0 when it cannot be read."""
    try:
        return psutil.Process(pid).create_time()
    except (psutil.Error, OSError):
        return 0.0


# Per record: how far it was read and what the rows read so far left behind. Only a shortcut: a record read from
# its start again gives the same facts, so a restart of the backend loses nothing.
_scans: dict[str, tuple[int, RecordFacts]] = {}
# The sleep, the account patrols (in their threads) and the rollover watch read the same records: one reads at a time,
# or two would fold the same rows into the same facts twice.
_scans_lock = threading.Lock()


def record_facts_of(record: Path) -> RecordFacts:
    """The facts of a whole conversation record, reading only what was written since the last call."""
    with _scans_lock:
        return _record_facts_of(record)


def _record_facts_of(record: Path) -> RecordFacts:
    key = str(record)
    offset, facts = _scans.get(key, (0, RecordFacts()))
    if record.stat().st_size < offset:
        offset, facts = 0, RecordFacts()
    read_bytes, carry = 0, b""
    with record.open("rb") as fh:
        fh.seek(offset)
        while chunk := fh.read(READ_CHUNK_BYTES):
            read_bytes += len(chunk)
            data = carry + chunk
            cut = data.rfind(b"\n") + 1          # a last line without a newline is still being written
            for raw in data[:cut].split(b"\n"):
                _fold_line(facts, raw)
            carry = data[cut:]
    _scans[key] = (offset + read_bytes - len(carry), facts)
    return dataclasses.replace(facts)


def _fold_line(facts: RecordFacts, raw: bytes) -> None:
    if not raw.strip():
        return
    try:
        fold_row(facts, json.loads(raw))
    except ValueError:
        logger.debug("sleep: a line of a record could not be parsed")


def last_activity(record: Path, scanned: RecordFacts) -> float | None:
    """When the conversation last did anything that keeps a tab awake (unix seconds): the newest row time of the
    record (`scanned`, its facts) and of the records of its sub-agents, without the rows of a warm's turn that went as
    asked (`RecordFacts.last_real_row_at`). None when the record has rows with a time but no other than a warm's;
    one with no row time at all counts by its modification time."""
    return last_activities(record, scanned)[0]


def last_activities(record: Path, scanned: RecordFacts) -> tuple[float | None, float]:
    """`last_activity`, and with it when the conversation last wrote any row, a warm's too (= what the account
    fallback reads as the age of the prompt cache). The sub-agents' records are read once for both."""
    real, anything = _activities_of(record, scanned)
    for path in record.with_suffix("").joinpath("subagents").rglob("*.jsonl"):
        try:
            sub_real, sub_any = _activities_of(path, record_facts_of(path))
        except OSError:
            continue
        real = sub_real if real is None else real if sub_real is None else max(real, sub_real)
        anything = max(anything, sub_any)
    return real, anything


def _activities_of(record: Path, scanned: RecordFacts) -> tuple[float | None, float]:
    """The two times of one record: the newest row that is not a warm's (None when the rows it has are a warm's only)
    and the newest row of any kind. A record with no row time counts by its modification time for both."""
    if scanned.last_row_at is None:
        modified = record.stat().st_mtime
        return modified, modified
    return scanned.last_real_row_at, scanned.last_row_at


def _node_of(process: psutil.Process, children: tuple[ProcessNode, ...]) -> ProcessNode:
    """The process as the judgement reads it: its own name and the base names of its first arguments, `children`, and
    whether it is the file watch. One that cannot be read has the name `?` (= it counts as work)."""
    names: list[str] = []
    arguments: list[str] = []
    started_at: float | None = None
    try:
        started_at = process.create_time()
        names.append(Path(process.name()).name)
        arguments = process.cmdline()
        names.extend(Path(arg).name for arg in arguments[:NAMED_ARGUMENTS] if arg and not arg.startswith("-"))
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        # benign: a process that ended or cannot be read keeps what was read so far; no name at all reads as `?` (= work)
        pass
    return ProcessNode(names=tuple(dict.fromkeys(name for name in names if name)) or ("?",), children=children,
                       is_file_watch=FILE_WATCH_ARGUMENT in arguments, started_at=started_at)


def process_tree(pid: int, *, pane_look: PaneLook | None = None) -> tuple[ProcessNode, ...]:
    """The processes under `pid`, as a tree. A process that cannot be read has the name `?` (= it counts as work).
    With `pane_look` the children are the ones of that look, else each process asks the system."""
    budget = [PROCESS_COUNT_MAX]

    def below(parent: psutil.Process, depth: int) -> tuple[ProcessNode, ...]:
        if depth >= PROCESS_DEPTH_MAX:
            return ()
        try:
            children = parent.children() if pane_look is None else pane_look.children_of(parent)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            return ()
        nodes = []
        for child in children:
            if budget[0] <= 0:
                break
            budget[0] -= 1
            nodes.append(_node_of(child, below(child, depth + 1)))
        return tuple(nodes)

    try:
        return below(psutil.Process(pid), 0)
    except psutil.NoSuchProcess:
        return ()


def _quiet_since(activity: float | None, started: float) -> float | None:
    """Minutes since `activity`, or since `started` (the claude's start or the tab's last waking) when that is later;
    None when there is no activity to count from."""
    return (time.time() - max(activity, started)) / 60 if activity is not None else None


def _turn_open(session_id: str, pid: int) -> bool:
    """Whether claude is answering or a message waits in its queue. This is what the hooks tell (= the last one is not
    a `Stop`, or a `UserPromptSubmit` came after it), read from the state they and the record leave: the busy flag
    that a `Stop` ends and a `UserPromptSubmit` sets again, and the count of messages queued behind a turn. A mark left
    by a claude that ended is not a turn of the claude `pid`."""
    state = stream_states.get(session_id)
    if state is not None and state.queued_sends > 0:
        return True
    return is_busy(session_id) and not _is_mark_of_an_ended_claude(session_id, pid)


def _is_mark_of_an_ended_claude(session_id: str, pid: int) -> bool:
    """Whether the working mark stands only for a turn that a claude before `pid` never finished: the record ends in a
    tool call made before `pid` started (the mark is worked out from the record too, `jsonl/session_status.py`), the
    screen shows no spinner and no prompt was given to `pid`. A prompt raises the mark before its row is written, so
    the record alone does not tell."""
    state = stream_states.get(session_id)
    started = claude_started_at(pid)
    if state is not None and (state.pane_working or (state.prompted_at is not None and state.prompted_at >= started)):
        return False
    record = jsonl_watcher.get_jsonl_for(session_id)
    if record is None:
        return False
    try:
        scanned = record_facts_of(record)
    except OSError:
        return False
    return scanned.awaiting_tool_result and not scanned.without_ended(time.time(), started).awaiting_tool_result


def _account_pending(session_id: str) -> bool:
    """Whether the account fallback or hold asked the tab for a break or owes it a "carry on" (= the tab is theirs), or
    the tab is still to be told it was cut off (`lost_resume/`)."""
    meta = sessions_meta.get(session_id)
    return meta is not None and (meta.owes_carry_on or meta.pause_asked_at is not None or meta.hold_asked_at is not None
                                 or meta.lost is not None)


def gather(session_id: str, minutes: int, by_hand: bool = False, stopped_by_limit: bool = False,
           reported: bool = False, ignoring: frozenset[str] = frozenset(), *, read_all: bool = False,
           pane_look: PaneLook | None = None) -> SleepFacts:
    """Read the facts about a tab, cheapest first, and stop at the first condition that fails. `minutes` is how long
    the tab must have been quiet; `by_hand` reads for a sleep its parent asked for, `stopped_by_limit` for a tab
    whose turn a usage limit stopped and `reported` for a child that reported its work done (= `judge`), so the facts
    those leave out are read past, as are the conditions in `ignoring`. `read_all` reads every fact whatever fails
    (= the warm names all its reasons); a tab without a claude still has nothing more to read. `pane_look` is the look
    at the panes and processes one request takes for many tabs; without it they are read now, as what acts on a tab
    must."""
    look = look_for_claude(session_id, pane_look=pane_look)
    pid = look.pid
    if pid is None:
        return SleepFacts(claude_running=False) if look.is_known else SleepFacts(claude_unknown=True)
    facts = SleepFacts(claude_running=True)
    facts = dataclasses.replace(facts, starting=not input_ready.is_ready(session_id), turn_open=_turn_open(session_id, pid),
                                on_voice_call=is_session_on_call(session_id),
                                account_pending=_account_pending(session_id),
                                permission_open=window_state.is_open(session_id))
    if not read_all and judge(facts, minutes, by_hand, stopped_by_limit, reported, ignoring):
        return facts
    record = jsonl_watcher.get_jsonl_for(session_id)
    claude_started = claude_started_at(pid)
    try:
        scanned = record_facts_of(record) if record is not None else None
        activity, row_activity = last_activities(record, scanned) if record is not None and scanned else (None, None)
        started = max(_woken_at.get(session_id, 0.0), claude_started)
        quiet = _quiet_since(activity, started)
        row_quiet = _quiet_since(row_activity, started)
    except OSError:
        scanned, activity, started, quiet, row_quiet = None, None, 0.0, None, None
    facts = dataclasses.replace(facts, record_found=quiet is not None, quiet_minutes=quiet,
                                last_row_quiet_minutes=row_quiet,
                                answered_since_start=activity > started if activity is not None else None)
    if record is None or (not read_all and judge(facts, minutes, by_hand, stopped_by_limit, reported, ignoring)):
        return facts
    facts = dataclasses.replace(facts, context_pct=context_pct_of(session_id),
                                rollover_asks=rollover.close_requests(record),
                                ends_in_limit_stop=scanned is not None and scanned.limit_stop is not None)
    if not read_all and judge(facts, minutes, by_hand, stopped_by_limit, reported, ignoring):
        return facts
    facts = dataclasses.replace(facts, record=scanned.without_ended(time.time(), claude_started) if scanned else None)
    if not read_all and judge(facts, minutes, by_hand, stopped_by_limit, reported, ignoring):
        return facts
    tree = process_tree(pid, pane_look=pane_look)
    return dataclasses.replace(facts, processes=tree, foreign_processes=foreign_processes(tree))
