"""What the client does about a tab whose claude went away in the middle of its work. Pure: it takes what was read about
the tab and answers; it reads no file, no process and no state.

Finding (`find`, a tab with no mark) answers `NOTHING`, `MARK` (keep the stop as the tab's `lost` mark), `START_NEW`
(the tab was to start a new conversation with a first message: start it with that message) or `GIVE_UP_NEW` (it could
not be started: tell its parent, or the operator).

Delivering (`deliver`, a tab with a mark) answers:
- `DELIVERED`: the conversation holds the message and something was said after it: the mark and the debts it stands for
               are over. A claude that went away before it said anything is told again, and counted.
- `DROP`:      the stop no longer stands (the conversation was replaced, the operator ended it, a child reported) or was
               misread (a claude was there all along): forget the mark.
- `GIVE_UP`:   the tab could not be told: tell its parent, or the operator.
- `WAIT`:      not now.
- `WAKE`:      start the tab's claude and send the message (`wake_order` says which tabs get to start).
- `SEND`:      send the message to the claude that runs.

Used by `lost_envelope.py`'s callers and the patrol.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from backend._common.lost_mark import LostMark, LostTask
from backend.child_watch.child_memo import DONE, STUCK, WORKING
from backend.error_resume.login_judgement import is_login_stop
from backend.sleep.record_facts import RecordFacts

# What tmux says of the tab's claude. Only `ABSENT` is an answer that there is none.
ABSENT = "absent"
PRESENT = "present"
UNKNOWN = "unknown"
STARTING = "starting"

NOTHING = "nothing"
MARK = "mark"
START_NEW = "start_new"
GIVE_UP_NEW = "give_up_new"
DELIVERED = "delivered"
DROP = "drop"
GIVE_UP = "give_up"
WAIT = "wait"
WAKE = "wake"
SEND = "send"

# A stop whose last row is older than this is not looked for: carrying on work a day old does more harm than good.
MAX_AGE_SEC = 24 * 60 * 60
# How long after a finding the client goes on trying before it gives up.
GIVE_UP_SEC = 24 * 60 * 60
# How many times one stop is told before the client gives up.
SEND_LIMIT = 3
# How long after a message its row may still be missing: a claude being started takes about two minutes.
UNTAKEN_SEC = 3 * 60
# How many tabs are started at once.
WAKE_SLOTS = 4


@dataclass(frozen=True)
class Sighting:
    """What was read about a tab with no mark.

    claude:            `ABSENT` / `PRESENT` / `UNKNOWN` / `STARTING`
    facts:             what its conversation record says (as read, without `without_ended`), None when the tab has no
                       conversation to reopen
    shell_busy:        a command runs in the pane's shell
    absent_before:     the look before found no claude either
    owes_new_message:  the tab was to start a new conversation with a first message that was not sent
    new_tries, new_first_tried_at, new_tried_at, new_gave_up:
                       how often and when that start was set about, and whether it was given up on
    new_conversation:  the tab is marked to start a new conversation (= after a restart of it by the operator)
    asleep, held:      put to sleep; stopped by the account's hold line
    launch_owed:       a move left it without the claude it is owed
    takes_asks:        a tab set up for a program to ask
    child:             a child tab; `parent_known`: its parent's tab exists; `memo_state`: the state in its memo
    parent_told:       the parent was told that the child stopped at this very row
    owes_carry_on:     the client owes it a message to carry on; `asked_to_stop`: it was asked to come to a break
    gated:             no account it may run on is under its line (read for a tab that owes a new conversation)
    """
    claude: str
    facts: RecordFacts | None
    shell_busy: bool = False
    absent_before: bool = False
    owes_new_message: bool = False
    new_tries: int = 0
    new_first_tried_at: float | None = None
    new_tried_at: float | None = None
    new_gave_up: bool = False
    new_conversation: bool = False
    asleep: bool = False
    held: bool = False
    launch_owed: bool = False
    takes_asks: bool = False
    child: bool = False
    parent_known: bool = True
    memo_state: str = ""
    parent_told: bool = False
    owes_carry_on: bool = False
    asked_to_stop: bool = False
    gated: bool = False


def find(tab: Sighting, given_up: str | None, now: float) -> str:
    """What to do about a tab with no mark. `given_up` is the stop the client gave up on last."""
    if tab.claude != ABSENT or tab.shell_busy:
        return NOTHING
    if tab.owes_new_message:
        return _find_owed(tab, now)
    if tab.new_conversation or tab.asleep or tab.held or tab.launch_owed or tab.takes_asks or tab.facts is None:
        return NOTHING
    if tab.child and (tab.memo_state in (DONE, STUCK) or not tab.parent_known):
        return NOTHING
    return _find_by_record(tab, tab.facts, given_up, now)


def _find_owed(tab: Sighting, now: float) -> str:
    """`find` for a tab whose new conversation is still to be opened with the words its record keeps. Nothing is typed
    on the first look without a claude, the tries are apart by `UNTAKEN_SEC`, and they end as those of a message do."""
    if tab.new_gave_up or not tab.absent_before:
        return NOTHING
    on_its_way = tab.new_tried_at is not None and now - tab.new_tried_at < UNTAKEN_SEC
    day_over = tab.new_first_tried_at is not None and now - tab.new_first_tried_at >= GIVE_UP_SEC
    if day_over or tab.new_tries >= SEND_LIMIT and not on_its_way:
        return GIVE_UP_NEW
    return NOTHING if on_its_way or tab.gated else START_NEW


def _find_by_record(tab: Sighting, facts: RecordFacts, given_up: str | None, now: float) -> str:
    """`find` for a tab that may be carried on: by how its conversation ends."""
    if facts.stopped_by_hand or is_login_stop(facts.blocked_stop):
        return NOTHING
    last = facts.last_said
    if last is None or not last.uuid or last.at is None or now - last.at > MAX_AGE_SEC or last.uuid == given_up:
        return NOTHING
    errored = any(stop is not None for stop in (facts.error_stop, facts.blocked_stop, facts.limit_stop,
                                                facts.continuation_owed))
    pending = (facts.turn_open or bool(facts.background_open) or facts.wakeup_owed is not None
               or facts.cron_open > 0)
    if tab.child and tab.parent_told and (errored or not pending):
        return NOTHING
    working_child = tab.child and tab.memo_state == WORKING
    if pending or errored or tab.owes_carry_on or tab.asked_to_stop or working_child:
        return MARK
    return NOTHING


def mark_of(claude_sid: str, facts: RecordFacts, now: float) -> LostMark:
    """The mark of the stop the conversation `claude_sid` ends in, found at `now`. Call it when `find` says `MARK`."""
    last = facts.last_said
    assert last is not None and last.at is not None     # `find` says `MARK` only then
    return LostMark(
        claude_sid=claude_sid, stop=last.uuid, stopped_at=last.at, found_at=now,
        tasks=tuple(LostTask(task.id, task.kind, task.what) for task in facts.background_open),
        bookings=_bookings_in_words(facts))


def _bookings_in_words(facts: RecordFacts) -> tuple[str, ...]:
    """The wake-up and the cron jobs not delivered, one line each."""
    words: list[str] = []
    wakeup = facts.wakeup_owed
    if wakeup is not None:
        due = wakeup.booked_at + (wakeup.delay_sec or 0)
        words.append(f"ScheduleWakeup {datetime.fromtimestamp(due):%m-%d %H:%M}")
    for job in facts.cron_jobs:
        words.append(f"cron {job.expression or '?'}" + (" (1 回)" if job.recurring is False else ""))
    return tuple(words)


@dataclass(frozen=True)
class Delivery:
    """What was read about a tab with a mark.

    claude:            `ABSENT` / `PRESENT` / `UNKNOWN` / `STARTING`
    claude_sid:        the conversation the tab would reopen now
    facts:             what its record says now
    claude_started_at: when the claude now running started (epoch seconds, 0 when it cannot be read)
    found_this_look:   the mark was written by this look
    reported:          a child that reported its work
    answering:         a turn is being answered
    window_open:       a permission window or a question waits for a person
    shell_busy:        a command runs in the pane's shell
    gated:             the account it is on and the one it would move to are both at their line
    at_break:          the claude that runs is at a break
    held:              stopped by the account's hold line, until the operator continues it
    """
    claude: str
    claude_sid: str
    facts: RecordFacts
    claude_started_at: float = 0.0
    found_this_look: bool = False
    reported: bool = False
    answering: bool = False
    window_open: bool = False
    shell_busy: bool = False
    gated: bool = False
    at_break: bool = False
    held: bool = False


def deliver(tab: Delivery, mark: LostMark, now: float) -> str:
    """What to do about a tab with the mark `mark`."""
    facts = tab.facts
    # the message itself is not part of what was said (`RecordFacts.last_said`), so a row after the stop is an answer
    said_since = facts.last_said is not None and facts.last_said.uuid != mark.stop
    if facts.told_of_stop == mark.stop and said_since:
        return DELIVERED
    if tab.claude_sid != mark.claude_sid or facts.stopped_by_hand or tab.reported:
        return DROP
    if tab.claude == PRESENT and 0 < tab.claude_started_at < mark.found_at:
        return DROP
    if tab.found_this_look:
        return WAIT
    # no row is written while claude thinks: an answer to the message under way is not given up on
    if facts.told_of_stop == mark.stop and tab.answering:
        return WAIT
    if mark.sent_at is not None and now - mark.sent_at < UNTAKEN_SEC:
        return WAIT
    if mark.sent_count >= SEND_LIMIT or now - mark.found_at >= GIVE_UP_SEC:
        return GIVE_UP
    if tab.claude in (UNKNOWN, STARTING) or tab.answering or tab.window_open or tab.shell_busy or tab.gated or tab.held:
        return WAIT
    if tab.claude == ABSENT:
        return WAKE
    return SEND if tab.at_break else WAIT


@dataclass(frozen=True)
class Waking:
    """A tab `deliver` says to `WAKE`: its id, its parent's (None for a tab that is no child), when it stopped and when
    a start of it last came to nothing (0 = never)."""
    session_id: str
    parent_id: str | None
    stopped_at: float
    missed_at: float = 0.0


def wake_order(waiting: tuple[Waking, ...], *, being_woken: int, parents_to_come: frozenset[str],
               short_of_memory: bool) -> list[str]:
    """The tabs to start now, in order: tabs before children, and within each the newest stop first; behind all of them
    those a start came to nothing for, the longest ago first. `being_woken` tabs are being started already;
    `parents_to_come` are the tabs with a mark whose claude is not up yet, whose children come after them; a machine
    short of memory starts none."""
    if short_of_memory:
        return []
    ready = [tab for tab in waiting if tab.parent_id not in parents_to_come]
    ready.sort(key=lambda tab: (tab.missed_at, tab.parent_id is not None, -tab.stopped_at))
    return [tab.session_id for tab in ready[:max(0, WAKE_SLOTS - being_woken)]]
