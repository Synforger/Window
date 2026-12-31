"""What a conversation record says about work that a sleeping claude would lose: a wake-up it scheduled, a cron
job it created (`bookings.py` says when those two are over), a tool call that has no result yet; and when the
conversation last did anything. Pure: it folds the rows of a record one by one and touches no file; `sleep_sensors.py`
reads the record and feeds the rows.

It also keeps what the tab that lost its claude in the middle of its work is read from: whether the last turn was
never answered to its end (`turn_open`), the tasks left in the background with no end (`background_open`,
`background_tasks.py` says which rows start and end one), the bookings not delivered yet (`wakeup_owed`, `cron_jobs`),
the last row of what was said before the stop (`last_said`), whether the operator ended it (`stopped_by_hand`) and the
stop the client told it of (`told_of_stop`).

It also keeps what the warm of a quiet tab reads (`backend/cache_warm/`): when the conversation last called the API,
whether its last turn ended cleanly, and the warms since the last row that was not one. A usage limit or an API error
that ends a warm's turn books nothing to carry on (no `continuation_owed`, no `error_stop`): the turn was the client's,
and carrying it on would start the work it waits on. Such a turn does not keep the tab awake either: the rows of a warm
that went as asked leave `last_real_row_at` alone, which is what the sleep's quiet time counts from.

Used by the sleep judgement (`sleep_judgement.py`) and the warm (`cache_warm/warm_sensors.py`).
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import datetime

from backend.cache_warm.warm_envelope import is_warm_prompt, is_warm_reply
from backend.fork.fork import is_limit_stop_row
from backend.jsonl.jsonl_predicates import (
    CLIENT_NOTICE_OPENING,
    HARNESS_XML_RE,
    INTERRUPT_USER_RE,
    TAB_OPEN_OPENING,
    TERMINAL_COMMAND_RE,
    agent_message_sender,
    blocks_text,
    is_api_error_resume,
    is_blocking_error_row,
    is_continuable_error_row,
    is_meta,
    is_sidechain,
    is_user_prompt,
    lost_stop_told,
    queued_prompt_text,
    unwrap_pasted,
)
from backend.sleep.background_tasks import (
    NOTIFICATION_ORIGIN,
    BackgroundTask,
    StartingCall,
    ended_ids,
    result_ids,
    says_only_left_behind,
    started_task,
    starting_calls,
)
from backend.sleep.bookings import (
    CronJob,
    Wakeup,
    cron_job_of,
    is_cron_job_over,
    is_wakeup_over,
    wakeup_of,
    with_job_ids,
    without_cron_job,
)

# The `model` of an assistant row Claude Code wrote itself, with no call to the API behind it.
SYNTHETIC_MODEL = "<synthetic>"
SCHEDULE_WAKEUP = "ScheduleWakeup"
# The notices Claude Code writes as `system` rows (subtype `informational`) when a usage limit stops it and when the
# limit is over. The first books a continuation that Claude Code sends itself once the limit resets ("Usage limit
# reached · continuing automatically at 2am", or "... reached again ..."); the second says it is sending it now.
LIMIT_REACHED_NOTICE = "Usage limit reached"
LIMIT_RESET_NOTICE = "Usage limit reset"
# The kinds of `origin` of a prompt that settle the continuation a limit stop left owed: a person's words (or a message typed into the terminal)
# and the continuation Claude Code sends itself. A background task's notification does not.
SETTLING_ORIGINS = frozenset({"human", "auto-continuation"})
# The commands that end the claude: the turn going on, if any, ends with it, and nothing of it is to be carried on.
EXIT_COMMANDS = ("<command-name>/exit</command-name>", "<command-name>/quit</command-name>")
END_TURN = "end_turn"
# The prompts the client types into a tab it opens again: rows about the stop, not what was said before it.
OPENING_AGAIN = (CLIENT_NOTICE_OPENING, TAB_OPEN_OPENING)
# The `cronKind` of the row claude code writes when the wake-up of `ScheduleWakeup` is delivered.
WAKEUP_FIRE_KIND = "loop"
CRON_CREATE = "CronCreate"
CRON_DELETE = "CronDelete"
# How much of a broken warm's words the log carries (= enough to tell what the claude started on).
BROKE_REPLY_HEAD = 40


@dataclass(frozen=True)
class LimitStop:
    """A turn that a usage limit ended: the uuid of the row Claude Code wrote for it, and its time (unix seconds)."""
    uuid: str
    at: float


@dataclass(frozen=True)
class ErrorStop:
    """A turn that an API error ended, passing (`jsonl_predicates.is_continuable_error_row`) or not
    (`is_blocking_error_row`): the uuid and time (unix seconds) of the error row, its `error`, its cause (`apiError`,
    else `streamCutCause`, else empty) and the first line of its words."""
    uuid: str
    at: float
    error: str
    cause: str
    words: str


@dataclass(frozen=True)
class SaidRow:
    """A row of what was said in the conversation: its uuid and its time (unix seconds, None when it has none)."""
    uuid: str
    at: float | None


@dataclass
class RecordFacts:
    """The state the rows read so far leave behind.

    cron_open:            CronCreate calls not yet matched by a CronDelete; `without_ended` leaves out the ones over
    wakeup_pending:       a ScheduleWakeup was called after the last user prompt (= nothing delivered it yet) and not
                          stopped; `without_ended` sets it back once the wake-up is over
    wakeup:               the latest ScheduleWakeup, None when its row has no time (= then it is never over)
    cron_jobs:            the jobs behind `cron_open`, as far as they were read
    awaiting_tool_result: the last row of the conversation is a tool call that has no result yet (= claude waits for
                          an answer, a permission, or a tool that is still running); `without_ended` sets it back when
                          the claude that made the call has ended
    awaiting_since:       the time (unix seconds) of that call, None when its row has no time (= then it is waited for)
    limit_stop:           the usage-limit stop the conversation ends in, None when it does not (= a limit row, the
                          API-error row or Claude Code's notice, is forgotten by any prompt or answer after it)
    continuation_owed:    the usage-limit stop whose continuation is still owed, None when there is none. Claude Code
                          books a continuation at a limit and sends it itself when the limit resets, but only the
                          claude that booked it does: a claude started again (moved to another account, put to sleep)
                          has lost it. It is settled by Claude Code's notice that the limit is over, a person's
                          prompt, or a message typed into the terminal; answers to background notifications in
                          between leave it owed
    error_stop:           the passing API error the conversation ends in, None when it does not (= any row of the
                          conversation after it, a prompt, an answer, a tool result, a hidden row or the mark of an
                          interruption, forgets it)
    error_streak:         how many turns in a row, counted back from the end, the client's message to carry on after
                          an API error (`backend/error_resume/`) started and a passing API error ended. A turn that
                          anything else started sets it back to 0. The answer a turn wrote before its error does not:
                          a reply cut off mid-way always writes its first part before the error, so a fault that keeps
                          cutting replies would otherwise never be counted
    error_turn_open:      the turn going on was started by that message and has not ended in an error yet
    blocked_stop:         the API error the conversation ends in that a message to carry on meets again (the sign-in,
                          the billing, the model, ...), None when it does not; forgotten like `error_stop`
    turn_sender:          the address of the tab whose message started the turn going on (`agent_message_sender`), ""
                          when something else did
    turn_started_at:      the time (unix seconds) of the prompt that started the turn going on, whoever gave it; a
                          prompt queued while claude worked starts none. None when none
    last_ok_turn_at:      `turn_started_at` of the newest answer the API gave (not an error, not a row Claude Code
                          wrote itself): the login worked for a turn begun then. None when none
    last_row_at:          the time (unix seconds) of the newest row that carries one, None when no row does. This is
                          when the conversation last did anything, a warm's rows included: a running claude also
                          rewrites its record without adding a row, so the file's modification time says nothing
                          about the conversation
    last_real_row_at:     the same, without the rows of a warm's turn that went as asked (= the warm's envelope, its
                          `warm-ok` and what Claude Code writes between them). Only the sleep's quiet time reads it, so
                          a warm does not keep a tab awake; a row of a sub-agent, and a row of a warm's turn once the
                          warm broke, count. `last_row_at` stays as it is for the readers that want a warm's rows
    last_answer_at:       the time (unix seconds) of the newest answer that carries usage (= the conversation last
                          called the API then, which is when its prompt cache was last written or read), None when none
    last_turn_clean:      the last turn ended in an answer that stopped at its end (`end_turn`): not cut by an
                          interruption, an API error, a usage limit or the length of the answer
    warm_count:           the warms (`cache_warm.warm_envelope`) since the last row that was not part of one
    warm_turn_open:       the turn going on was started by a warm. A warm's turn ends at the next prompt (any origin)
                          or prompt queued while claude worked
    warm_broken:          a warm's turn called a tool or answered other words than the one asked for (= kept for the
                          whole conversation)
    warm_broke_by:        what broke it first: `tool=<name>`, or `reply=<the head of the words>` ("" while unbroken)
    warm_stopped:         the last warm's turn was ended by a usage limit or an API error (= set back by a row that
                          is not part of a warm)
    turn_open:            the last turn was never answered to its end: the conversation stops at a prompt, at a tool
                          call or result, or at an answer that did not stop at `end_turn` with words in it. A turn that
                          claude code timed (`turn_duration`), or that an interruption, `/exit`, a usage limit or an API
                          error ended, is over, and a warm's turn is not one. What claude code writes by itself when it
                          opens a cut conversation again (the answer "No response requested.", the notice of the tasks
                          left behind) neither opens nor ends a turn
    wakeup_owed:          the latest `ScheduleWakeup` that was neither stopped nor delivered, whatever the time (= a tab
                          with no claude still owes it past its time). `without_ended` leaves it
    last_said:            the newest row of what was said: a prompt, an answer of the API or a tool's result. Not a
                          hidden row, a row claude code wrote itself, a warm's row, or what is written when a
                          conversation is opened again (`OPENING_AGAIN`, the notice of the tasks left behind), so it
                          stays the same however often a stopped conversation is opened. None when there is none
    stopped_by_hand:      the last turn was ended by the operator: an interruption or `/exit`, with nothing said since
    told_of_stop:         the `stop` of the newest `lost-resume` message of the client the conversation holds, "" when none
    background_open:      the tasks left in the background that nothing has ended, oldest first
    starting:             the calls with no result yet that may leave such a task
    """
    cron_open: int = 0
    wakeup_pending: bool = False
    awaiting_tool_result: bool = False
    last_row_at: float | None = None
    last_real_row_at: float | None = None
    limit_stop: LimitStop | None = None
    continuation_owed: LimitStop | None = None
    error_stop: ErrorStop | None = None
    error_streak: int = 0
    error_turn_open: bool = False
    blocked_stop: ErrorStop | None = None
    turn_sender: str = ""
    turn_started_at: float | None = None
    last_ok_turn_at: float | None = None
    last_answer_at: float | None = None
    last_turn_clean: bool = False
    warm_count: int = 0
    warm_turn_open: bool = False
    warm_broken: bool = False
    warm_broke_by: str = ""
    warm_stopped: bool = False
    wakeup: Wakeup | None = None
    cron_jobs: tuple[CronJob, ...] = ()
    awaiting_since: float | None = None
    turn_open: bool = False
    background_open: tuple[BackgroundTask, ...] = ()
    starting: tuple[StartingCall, ...] = ()
    wakeup_owed: Wakeup | None = None
    last_said: SaidRow | None = None
    stopped_by_hand: bool = False
    told_of_stop: str = ""

    def without_ended(self, now: float, claude_started_at: float) -> "RecordFacts":
        """These facts as they stand at `now` for a claude started at `claude_started_at` (unix seconds, 0 when
        unknown): without the wake-up and the cron jobs that are over (`bookings.py`), and without the wait for a tool
        call made before that claude started, whose result never comes, and the background tasks started before it,
        which ended with the process that ran them."""
        jobs = tuple(job for job in self.cron_jobs if not is_cron_job_over(job, now))
        woken = self.wakeup is not None and is_wakeup_over(self.wakeup, now, claude_started_at)
        left = self.awaiting_since is not None and self.awaiting_since < claude_started_at
        running = tuple(task for task in self.background_open if task.at is None or task.at >= claude_started_at)
        return dataclasses.replace(self, background_open=running,
                                   cron_jobs=jobs, cron_open=self.cron_open - (len(self.cron_jobs) - len(jobs)),
                                   wakeup_pending=self.wakeup_pending and not woken,
                                   awaiting_tool_result=self.awaiting_tool_result and not left)

    @property
    def stopped_by_limit(self) -> bool:
        """Whether the conversation ends in a turn that a usage limit stopped."""
        return self.limit_stop is not None


def _tool_calls(row: dict) -> list[dict]:
    content = (row.get("message") or {}).get("content")
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict) and block.get("type") == "tool_use"]


def _note_booking(facts: RecordFacts, row: dict, call: dict, stamp: float | None) -> None:
    """Note a tool call that books or drops a wake-up or a cron job."""
    name = call.get("name")
    tool_input = call.get("input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if name == SCHEDULE_WAKEUP:
        facts.wakeup_pending = tool_input.get("stop") is not True
        facts.wakeup = wakeup_of(tool_input, stamp) if stamp is not None else None
        facts.wakeup_owed = wakeup_of(tool_input, stamp or 0.0) if facts.wakeup_pending else None
        return
    if name == CRON_CREATE:
        job = cron_job_of(str(call.get("id") or ""), tool_input, stamp, row.get("version"))
        facts.cron_jobs = (*facts.cron_jobs, job)
    elif name == CRON_DELETE:
        facts.cron_jobs = without_cron_job(facts.cron_jobs, tool_input.get("id"))
    else:
        return
    facts.cron_open = len(facts.cron_jobs)


def row_time(row: dict) -> float | None:
    """The time a row carries (= its ISO `timestamp`), in unix seconds; None when it has none or it does not parse."""
    stamp = row.get("timestamp")
    if not isinstance(stamp, str):
        return None
    try:
        return datetime.fromisoformat(stamp).timestamp()
    except ValueError:
        return None


def limit_notice_of(row: dict) -> str | None:
    """Which of Claude Code's limit notices `row` is (`LIMIT_REACHED_NOTICE` / `LIMIT_RESET_NOTICE`), None for any
    other row."""
    if row.get("type") != "system" or row.get("subtype") != "informational":
        return None
    content = row.get("content")
    if not isinstance(content, str):
        return None
    for notice in (LIMIT_REACHED_NOTICE, LIMIT_RESET_NOTICE):
        if content.startswith(notice):
            return notice
    return None


def settles_a_limit_stop(row: dict) -> bool:
    """Whether a user row settles the continuation a limit stop left owed: a prompt whose origin is a person, a message
    typed into the terminal or Claude Code's own continuation. A row with no origin counts when it is a prompt (= records written before Claude
    Code marked origins)."""
    origin = row.get("origin")
    if isinstance(origin, dict):
        return origin.get("kind") in SETTLING_ORIGINS
    return is_user_prompt(row)


def _open_limit_stop(facts: RecordFacts, row: dict, stamp: float | None) -> None:
    """Note the stop `row` opens. A stop already open is kept: Claude Code writes the API-error row and its notice for
    the same stop, and the first of them is when it began. The continuation owed is likewise the first stop's until it
    is settled (= "Usage limit reached again" is the same booking). A stop of a warm's turn owes no continuation."""
    stop = LimitStop(uuid=str(row.get("uuid") or ""), at=stamp if stamp is not None else 0.0)
    if facts.limit_stop is None:
        facts.limit_stop = stop
    facts.last_turn_clean = False
    if facts.warm_turn_open:
        facts.warm_stopped = True
        return
    facts.turn_open = False
    if facts.continuation_owed is None:
        facts.continuation_owed = stop


def _error_stop_of(row: dict, stamp: float | None) -> ErrorStop:
    """The stop a passing API error row opens."""
    cause = row.get("apiError") or row.get("streamCutCause") or ""
    words = blocks_text((row.get("message") or {}).get("content")).strip().splitlines()
    return ErrorStop(uuid=str(row.get("uuid") or ""), at=stamp if stamp is not None else 0.0,
                     error=str(row.get("error") or ""), cause=str(cause), words=words[0] if words else "")


def _forget_error_stops(facts: RecordFacts) -> None:
    """Note that the conversation went on past the API error it ended in."""
    facts.error_stop = None
    facts.blocked_stop = None


def _start_turn(facts: RecordFacts, text: str | None) -> None:
    """Note a prompt that starts a turn: the client's message to carry on after an API error keeps the streak and opens
    its turn, any other prompt sets the streak back."""
    _forget_error_stops(facts)
    facts.turn_sender = agent_message_sender(text)
    if is_api_error_resume(text):
        facts.error_turn_open = True
    else:
        facts.error_streak = 0
        facts.error_turn_open = False


def _start_any_turn(facts: RecordFacts, text: str | None) -> None:
    """Note a prompt of any origin, as the warm counts it: a warm opens a warm's turn, anything else ends the warms."""
    facts.last_turn_clean = False
    if is_warm_prompt(text):
        facts.warm_count += 1
        facts.warm_turn_open = True
        return
    facts.warm_count = 0
    facts.warm_turn_open = False
    facts.warm_stopped = False


def _note_answer(facts: RecordFacts, row: dict, stamp: float | None, names: list[str]) -> None:
    """Note what an answer row says to the warm: its usage, how its turn stopped, and a warm's turn that broke."""
    message = row.get("message") or {}
    if isinstance(message.get("usage"), dict) and message["usage"] and stamp is not None:
        facts.last_answer_at = stamp if facts.last_answer_at is None else max(facts.last_answer_at, stamp)
    stop_reason = message.get("stop_reason")
    if stop_reason == "end_turn":
        facts.last_turn_clean = True
    elif stop_reason is not None:
        facts.last_turn_clean = False
    is_api_answer = row.get("isApiErrorMessage") is not True and message.get("model") != SYNTHETIC_MODEL
    if is_api_answer and facts.turn_started_at is not None:
        facts.last_ok_turn_at = facts.turn_started_at
    words = blocks_text(message.get("content"))
    if facts.warm_turn_open and (names or not is_warm_reply(words)):
        if not facts.warm_broken:
            facts.warm_broke_by = f"tool={names[0]}" if names else f"reply={_head(words)}"
        facts.warm_broken = True


def _head(words: str) -> str:
    """The head of an answer's words on one line, for the log."""
    return " ".join(words.split())[:BROKE_REPLY_HEAD]


def _set_turn(facts: RecordFacts, is_open: bool | None) -> None:
    """Note whether a row leaves the turn open (None: it says nothing of it). The rows of a warm's turn that goes as
    asked say nothing: the turn was the client's, and there is nothing of it to carry on."""
    if is_open is None or facts.warm_turn_open and not facts.warm_broken:
        return
    facts.turn_open = is_open


def _note_fire(facts: RecordFacts, row: dict) -> None:
    """Note a booking claude code delivered: a one-shot cron job is gone once it fired, and a fire that is no cron job's
    is the wake-up's."""
    if row.get("cronKind") != WAKEUP_FIRE_KIND:
        job = next((job for job in facts.cron_jobs if job.job_id and job.job_id == row.get("taskId")), None)
        if job is not None:
            if job.recurring is False:
                facts.cron_jobs = without_cron_job(facts.cron_jobs, job.job_id)
                facts.cron_open = len(facts.cron_jobs)
            return
    facts.wakeup_owed = None


def _note_said(facts: RecordFacts, row: dict, stamp: float | None) -> None:
    """Keep `row` as the last one said, when it is one (`RecordFacts.last_said`)."""
    kind = row.get("type")
    message = row.get("message") or {}
    if kind == "user":
        words = unwrap_pasted(blocks_text(message.get("content"))).lstrip()
        if is_meta(row) or row.get("isCompactSummary") or words.startswith(OPENING_AGAIN):
            return
    elif kind == "assistant":
        if message.get("model") == SYNTHETIC_MODEL or row.get("isApiErrorMessage") is True:
            return
    elif kind != "attachment" or (queued := queued_prompt_text(row)) is None or \
            unwrap_pasted(queued).lstrip().startswith(OPENING_AGAIN):
        return
    if facts.warm_turn_open and not facts.warm_broken or says_only_left_behind(row):
        return
    facts.last_said = SaidRow(uuid=str(row.get("uuid") or ""), at=stamp)


def _note_prompt_end(facts: RecordFacts, is_open: bool | None, text: str) -> None:
    """Note what a prompt says of how the turn ended: the operator ended it (`is_open` False: the mark of an
    interruption, `/exit`), or something was said since; and the stop it tells the tab of."""
    if is_open is not None:
        facts.stopped_by_hand = not is_open
    facts.told_of_stop = lost_stop_told(text) or facts.told_of_stop


def _turn_after_user_row(row: dict) -> bool | None:
    """Whether a user row leaves the turn open: a prompt and a tool's result wait for an answer, the mark of an
    interruption and `/exit` end the turn. None for a row that neither starts nor ends one: a hidden row, the summary of
    a compaction (written in the middle of a turn or between two), another command and its output, a command the
    operator ran with `!`, the notice of the tasks left behind."""
    if result_ids(row):
        return True
    if is_meta(row) or row.get("isCompactSummary") or says_only_left_behind(row):
        return None
    content = (row.get("message") or {}).get("content")
    words = blocks_text(content).strip()
    if INTERRUPT_USER_RE.match(words) or words.startswith(EXIT_COMMANDS):
        return False
    if not content or HARNESS_XML_RE.match(words) or TERMINAL_COMMAND_RE.match(words):
        return None
    return True


def _turn_after_answer(row: dict) -> bool | None:
    """Whether an answer row leaves the turn open. An error ends it; a row claude code wrote itself with no call to the
    API, and a row with nothing in it, say nothing."""
    if row.get("isApiErrorMessage") is True:
        return False
    message = row.get("message") or {}
    if message.get("model") == SYNTHETIC_MODEL or not message.get("content"):
        return None
    return message.get("stop_reason") != END_TURN or not blocks_text(message["content"]).strip()


def _note_background(facts: RecordFacts, row: dict, stamp: float | None) -> None:
    """Note the background tasks a row ends or starts, and the calls whose result it gives."""
    over = ended_ids(row)
    if over:
        facts.background_open = tuple(task for task in facts.background_open if task.id not in over)
    if row.get("type") != "user":
        return
    task = started_task(row, facts.starting, stamp)
    if task is not None:
        facts.background_open = (*(kept for kept in facts.background_open if kept.id != task.id), task)
    answered = result_ids(row)
    if answered:
        facts.starting = tuple(call for call in facts.starting if call.call_id not in answered)


def _is_prompt(row: dict) -> bool:
    """Whether a user row starts a turn, whoever gave it (= not a tool's result and not a hidden row)."""
    if is_meta(row):
        return False
    content = (row.get("message") or {}).get("content")
    return not (isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result"
                                                  for b in content))


def _prompt_text(row: dict) -> str | None:
    """The words of a user row that starts a turn someone gave (a prompt typed into the terminal, or the mark of an
    interruption); None for a tool result and a hidden row, which go on with the turn, and for a prompt Claude Code
    makes itself (a background task's notification), which gives no new work."""
    origin = row.get("origin")
    if is_meta(row) or isinstance(origin, dict) and origin.get("kind") != "human":
        return None
    content = (row.get("message") or {}).get("content")
    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return None
    return blocks_text(content)


def fold_row(facts: RecordFacts, row: object) -> None:
    """Take one row of the record into `facts`. Every row with a time moves `last_row_at`, and every one that is not
    part of a warm's turn that went as asked moves `last_real_row_at`; past that, rows of a sub-agent and rows that
    are not messages change nothing. The warm's turn is read once the row is folded, since it is the row itself that
    opens it (the envelope) or breaks it (a tool call, other words), and a row that ends it (a prompt) is not part of
    it.

    A user prompt of any origin ends a pending wake-up (= it is what the wake-up delivers). A prompt that claude
    queued while it worked counts only when a person typed it: a background notification is not the wake-up."""
    if not isinstance(row, dict):
        return
    stamp = row_time(row)
    _fold_message(facts, row, stamp)
    if stamp is None:
        return
    if facts.last_row_at is None or stamp > facts.last_row_at:
        facts.last_row_at = stamp
    in_a_warm = facts.warm_turn_open and not facts.warm_broken and not is_sidechain(row)
    if not in_a_warm and (facts.last_real_row_at is None or stamp > facts.last_real_row_at):
        facts.last_real_row_at = stamp


def _fold_message(facts: RecordFacts, row: dict, stamp: float | None) -> None:
    """What `fold_row` does with a row beyond its time."""
    if is_sidechain(row):
        return
    _note_background(facts, row, stamp)
    kind = row.get("type")
    if kind == "system":
        if row.get("subtype") == "turn_duration":
            _set_turn(facts, False)
        elif row.get("subtype") == "scheduled_task_fire":
            _note_fire(facts, row)
        notice = limit_notice_of(row)
        if notice == LIMIT_REACHED_NOTICE:
            _open_limit_stop(facts, row, stamp)
        elif notice == LIMIT_RESET_NOTICE:
            facts.continuation_owed = None
        return
    if kind == "attachment":
        queued = queued_prompt_text(row)
        if (row.get("attachment") or {}).get("type") == "queued_command":
            _start_any_turn(facts, queued)
            if ((row.get("attachment") or {}).get("commandMode") in ("prompt", NOTIFICATION_ORIGIN)
                    and not says_only_left_behind(row)):
                _set_turn(facts, True)
                _note_prompt_end(facts, True, blocks_text((row.get("attachment") or {}).get("prompt")))
            _note_said(facts, row, stamp)
        if queued is not None:
            _start_turn(facts, queued)
            facts.wakeup_pending = False
            facts.limit_stop = None
            facts.continuation_owed = None
        return
    if kind == "user":
        if _is_prompt(row):
            _start_any_turn(facts, blocks_text((row.get("message") or {}).get("content")))
        prompt = _prompt_text(row)
        if prompt is None:
            _forget_error_stops(facts)
        else:
            _start_turn(facts, prompt)
        # The summary a compaction writes is a user row in the middle of a turn, not the start of one.
        if stamp is not None and is_user_prompt(row) and not row.get("isCompactSummary"):
            facts.turn_started_at = stamp
        facts.awaiting_tool_result = False
        facts.limit_stop = None
        facts.cron_jobs = with_job_ids(facts.cron_jobs, row)
        if settles_a_limit_stop(row):
            facts.continuation_owed = None
        turn = _turn_after_user_row(row)
        _set_turn(facts, turn)
        _note_prompt_end(facts, turn, blocks_text((row.get("message") or {}).get("content")))
        _note_said(facts, row, stamp)
        if is_user_prompt(row):
            facts.wakeup_pending = False
        return
    if kind != "assistant":
        return
    if is_continuable_error_row(row):
        facts.awaiting_tool_result = False
        facts.limit_stop = None
        facts.last_turn_clean = False
        if facts.warm_turn_open:
            facts.warm_stopped = True
            _forget_error_stops(facts)
            return
        facts.turn_open = False
        facts.blocked_stop = None
        facts.error_stop = _error_stop_of(row, stamp)
        if facts.error_turn_open:
            facts.error_streak += 1
            facts.error_turn_open = False
        return
    _forget_error_stops(facts)
    if is_blocking_error_row(row) and not facts.warm_turn_open:
        facts.blocked_stop = _error_stop_of(row, stamp)
    if is_limit_stop_row(row):
        facts.error_turn_open = False
        facts.error_streak = 0
        facts.awaiting_tool_result = False
        _open_limit_stop(facts, row, stamp)
        return
    facts.limit_stop = None
    calls = _tool_calls(row)
    names = [call.get("name") or "" for call in calls]
    _note_answer(facts, row, stamp, names)
    answered = _turn_after_answer(row)
    _set_turn(facts, answered)
    if answered is not None:
        facts.stopped_by_hand = False
    _note_said(facts, row, stamp)
    facts.starting = (*facts.starting, *starting_calls(calls))
    if (row.get("message") or {}).get("stop_reason") == END_TURN:
        facts.starting = ()
    facts.awaiting_tool_result = bool(names)
    facts.awaiting_since = stamp if names else None
    for call in calls:
        _note_booking(facts, row, call, stamp)
