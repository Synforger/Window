"""Put rows into the run (the operator's press, a tab's add on words of theirs that ask, their answer on what a row waited for, the close of the row of the
run before it, a row of the run needing them first, or the time a waiting row starts at) and take them
out (`items.run_at`), and keep, as lines of the record, when their holders were told to start. A row put in does not wait: its wait is taken off, but one on
the operator. Whether a tab is at work now is not in the book: the caller gives it (`AtWork`, `TabLook`, `Seats`). Every choice of what to write is made
inside one transaction, so a press, the end of a wait and the patrol do not tell the same row to start twice. The patrol tells the holder of a row that
does not move again and again (`rules/nudge_clock.py`), counting from when the word before arrived, and finds the rows of the run held back by a row that
nobody moves (`rules/held_rows.py`). Nothing is sent here: the caller sends what it is given. Called by `doors/run_door.py`, `doors/notice_sender.py`,
`service/item_service.py` (a row the operator made or gave on the screen goes into the run when it is taken up), `service/link_service.py` (a line a row of the run
draws) and `service/wait_release_service.py` (a row freed by the closing of others goes in).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Collection, Mapping, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.notice import Notice
from backend.deck.refused import Refused
from backend.deck.rules import change_events, ended_waits, held_rows, nudge_clock, run_reason, run_state
from backend.deck.rules.approval_line import SAID_AT_KEY, Words, asking_tier_of, was_given_on_screen, writer_words
from backend.deck.rules.asking_forms import reads_as_a_request
from backend.deck.rules.dates import parse_time
from backend.deck.rules.done_news import seen_lines
from backend.deck.rules.ended_waits import Answer
from backend.deck.rules.notices import is_release
from backend.deck.rules.wait_until import UNTIL_WINDOW_KEY, Until, is_reached
from backend.deck.service import pending_notice_service
from backend.deck.store import event_log, item_rows, link_rows, pending_notice_rows, proposal_rows
from backend.deck.store.deck_database import DeckDatabase, book_name_of, kept_of
from backend.deck.vocabulary import CLOSED_STATES, EventKind, Level, LinkKind, NoticeKind, State
from backend.deck.writer import CHECK_WRITER, Writer


# Whether the tab of this id, or a child of it, is at work now: the light look of the screen and the press.
AtWork = Callable[[str], bool]
# What the tab of this id and its children do, read in full: the look of the patrol, which decides whom to tell again.
TabLook = Callable[[str], run_state.TabWork]


@dataclass(frozen=True, slots=True)
class Seats:
    """What the patrol and the screen know of the tabs besides what they do: the tab a word to a tier reaches (None when this machine has none), why a tab
    cannot take a word now (None when it can), and the child tabs of a tab."""

    tab_of: Callable[[str], str | None] = lambda tier: None
    stop_of: Callable[[str], str | None] = lambda tab_id: None
    children_of: Callable[[str], Sequence[run_state.ChildWork]] = lambda tab_id: ()


@dataclass(frozen=True, slots=True)
class Call:
    """A row whose holder (`tier`) is owed a word of the run."""

    item_id: int
    tier: str


@dataclass(frozen=True, slots=True)
class PutIn:
    """What putting rows into the run did: `started` went in, `refused` were left, each with its code, and `calls` are owed the word to start."""

    started: tuple[int, ...]
    refused: tuple[tuple[int, str], ...]
    calls: tuple[Call, ...]
    #: A stop still owed that named a row put in again, written again for the other rows it names.
    replacements: tuple[Notice, ...] = ()
    #: What bringing a row into a state it can be run from owes (a proposal that was decided by the press).
    notices: tuple[Notice, ...] = ()


@dataclass(frozen=True, slots=True)
class Stopped:
    """`working` and `queued` are the stopped rows their holders must hear of (begun, or told to begin); `replacements` are the notices still owed
    about other rows, written again without the stopped ones."""

    stopped: tuple[int, ...]
    working: tuple[Call, ...]
    queued: tuple[Call, ...]
    replacements: tuple[Notice, ...]


@dataclass(frozen=True, slots=True)
class _ToRead:
    """A row being worked on whose tabs the patrol reads: the last line of its record when they were chosen, and those tabs."""

    last_line: int
    tabs: frozenset[str]


@dataclass(frozen=True, slots=True)
class Patrolled:
    to_start: tuple[Call, ...] = ()
    to_nudge: tuple[Call, ...] = ()
    stuck: tuple[int, ...] = ()
    #: The `run_blocked` notices owed.
    blocked: tuple[Notice, ...] = ()
    #: The rows of the run that are told nothing because a tab of another machine holds them, which this one cannot read.
    unknown: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class _Owed:
    """What is still owed: the rows a word to start or go on with has not reached, and `(the row in the way, the held row)` of the blocked ones."""

    starts: frozenset[int]
    blocked: frozenset[tuple[int, int]]


@dataclass(frozen=True, slots=True)
class _Looks:
    """What the patrol read of the tabs, with the book free."""

    works: Mapping[str, run_state.TabWork]
    stops: Mapping[str, str | None]
    children: Mapping[str, Sequence[run_state.ChildWork]]

    def is_unknown(self, tab_id: str | None) -> bool:
        return tab_id is not None and self.works.get(tab_id, run_state.TabWork()).unknown

    def is_stopped(self, tab_id: str | None) -> bool:
        return tab_id is not None and self.stops.get(tab_id) is not None


class _Board:
    """The rows and lines of a book as one transaction or read sees them. `records` holds the records of rows already read of the
    book as it is, by row, and takes the ones read here; left out, each board reads its own."""

    def __init__(self, connection: sqlite3.Connection, records: dict[int, list[Event]] | None = None) -> None:
        self.connection = connection
        self._records: dict[int, list[Event]] = {} if records is None else records
        self.items: dict[int, Item] = {item.id or 0: item for item in item_rows.list_all(connection)}
        #: The numbers of the rows a list shows (a hidden row is read only as something another row needs).
        self.shown = frozenset(self.items)
        self.links = link_rows.list_all(connection)
        for link in self.links:
            if link.kind is LinkKind.DEPENDS and link.other_id is not None and link.other_id not in self.items:
                if (hidden := item_rows.get(connection, link.other_id)) is not None:
                    self.items[link.other_id] = hidden
        #: The rows each row needs.
        self.needs = held_rows.needs_of(self.links)

    def record(self, item_id: int) -> list[Event]:
        if item_id not in self._records:
            self._records[item_id] = event_log.read(self.connection, item_id)
        return self._records[item_id]

    def trace(self, item: Item, now: datetime) -> run_state.Trace:
        needed = self.needs.get(item.id or 0, ())
        return run_state.trace(self.record(item.id or 0), [self.record(other_id) for other_id in needed], now, doing=item.state is State.DOING)

    def is_at_work(self, item_id: int, at_work: AtWork) -> bool:
        """Whether a conversation that took the row up, or a child of one, is at work now."""
        return any(at_work(tab) for tab in run_state.taken_up_by(self.record(item_id)))

    def last_line(self, item_id: int) -> int:
        return max((line.id for line in self.record(item_id)), default=0)

    def to_read(self, now: datetime) -> dict[int, _ToRead]:
        """The rows of the run being worked on whose tabs a look could lead to a line for, by number."""
        found: dict[int, _ToRead] = {}
        for item_id in sorted(self.shown):
            item = self.items[item_id]
            if (item.state is State.DOING and run_state.ready(item, self.links, self.items, run_state.TAB_RUNNABLE_STATES)
                    and run_state.may_be_told_again(self.trace(item, now), now)):
                found[item_id] = _ToRead(self.last_line(item_id), frozenset(run_state.taken_up_by(self.record(item_id))))
        return found

    def stuck_and_in_hand(self, item: Item, now: datetime, at_work: AtWork) -> tuple[bool, bool, int | None]:
        """`run_state.is_stuck` and `run_state.in_hand` of the row, and the row that holds it back when that is why it is stuck."""
        found = self.trace(item, now)
        working = self.is_at_work(item.id or 0, at_work)
        blocker = self.red_blocker(item, now, at_work)
        refused = run_state.may_go_on(item, self.links, self.items) and pending_notice_service.refused_since_put_in(self.record(item.id or 0))
        stuck = blocker is not None or refused or run_state.is_stuck(item, self.links, self.items, found, at_work=working)
        # a press of a row the operator holds in its wait adds something: it lets the row go on
        return stuck, not self.is_stopped_on_words(item) and run_state.in_hand(item, found, now, stuck=stuck, at_work=working), blocker

    def is_held(self, item: Item, now: datetime) -> bool:
        """Whether a line holds the row of the run back, its holder has not lately put it to wait and the operator does not hold it in its wait."""
        return (held_rows.may_be_held(item, self.needs, self.items)
                and not held_rows.put_to_wait_by_holder(item, self.record(item.id or 0), now) and not self.is_stopped_on_words(item))

    def is_stopped(self, item_id: int) -> bool:
        """Whether the operator took the row out of the run or holds it in its wait."""
        return self.stopped_by_operator(item_id) or self.is_stopped_on_words(self.items[item_id])

    def holders_below(self, item: Item) -> list[int]:
        return held_rows.holders_below(item.id or 0, self.needs, self.items)

    def stood_since(self, item_id: int, now: datetime) -> int | None:
        """The number of the line that last moved the row, when that is `NUDGE_AFTER` old; None while it is newer."""
        line = held_rows.last_move(self.items[item_id], self.record(item_id))
        if line is None:
            return 0
        return line.id if run_state.is_due(line, now) else None

    def red_blocker(self, item: Item, now: datetime, at_work: AtWork) -> int | None:
        """The row that holds the held row `item` back and has made it stuck, None when it is not stuck that way."""
        if not self.is_held(item, now) or (item.state is State.DOING and self.is_at_work(item.id or 0, at_work)):
            return None
        record = self.record(item.id or 0)
        for blocker in self.holders_below(item):
            since = self.stood_since(blocker, now)
            if since is None or (self.items[blocker].state is State.DOING and self.is_at_work(blocker, at_work)):
                continue
            if held_rows.mark(record, held_rows.STUCK, blocker, max(since, held_rows.last_put_in(record))) is not None:
                return blocker
        return None

    def tabs_of_held(self) -> set[str]:
        """The tabs a look at the held rows asks about: those of the held rows being worked on and of the rows being worked on that may hold one."""
        asked: set[int] = set()
        for item_id in self.shown:
            item = self.items[item_id]
            if held_rows.may_be_held(item, self.needs, self.items):
                asked |= {number for number in (item_id, *self.holders_below(item)) if self.items[number].state is State.DOING}
        return {tab for number in asked for tab in run_state.taken_up_by(self.record(number))}

    def project_owner(self, item: Item) -> str | None:
        """The tier that owns the project (or milestone) the row is under, None when no tier does."""
        parent = self.items.get(item.parent_id or 0)
        return run_state.tier_named(parent.owner) if parent is not None else None

    def given_on_screen(self, item_id: int) -> bool:
        return was_given_on_screen(self.record(item_id))

    def is_held_or_asked_by(self, item: Item, writer: Writer) -> bool:
        """Whether the tab `writer`, or its tier, holds the row or asked for it."""
        return writer.holds(run_state.holder_of(item)) or writer.holds(asking_tier_of(self.record(item.id or 0)))

    def stopped_by_operator(self, item_id: int) -> bool:
        return run_state.stopped_by_operator(self.record(item_id))

    def is_stopped_on_words(self, item: Item) -> bool:
        """Whether the operator holds the row in its wait (`ended_waits.stopped_on_words`); the record is read only of a row that waits."""
        return item.state is State.WAITING and ended_waits.stopped_on_words(item, self.record(item.id or 0))

    def note(self, item_id: int, now: str, word: str, *, blocker: int | None = None) -> None:
        """Write a line of the run on the row (Deck's own, which is no touch of the row)."""
        about = {} if blocker is None else {held_rows.BLOCKER_KEY: blocker}
        event_log.append(self.connection, item_id, now, CHECK_WRITER, EventKind.PATROLLED, {run_state.RUN_KEY: word, **about})
        self._records.pop(item_id, None)

    def owed(self) -> _Owed:
        """What the notices neither delivered nor given up still owe."""
        starts: set[int] = set()
        blocked: set[tuple[int, int]] = set()
        for pending in pending_notice_rows.list_open(self.connection):
            notice = pending.notice
            if notice.kind is NoticeKind.RUN_BLOCKED:
                blocked |= {(notice.item_id, item_id) for item_id in run_state.blocked_numbers(notice.detail)}
            else:
                starts |= set(run_state.rows_asked_to_start(notice))
        return _Owed(frozenset(starts), frozenset(blocked))

    def take_off_wait(self, item: Item, now: str) -> None:
        """Take the wait off a row that goes into the run: it is to be taken up, and what its holder wrote before was about that wait."""
        after = item.with_changes(state=State.TODO, updated_at=now, waiting_on=None, wait_condition=None, next_check=None, wait_until=None)
        item_rows.replace(self.connection, after)
        event_log.append(self.connection, item.id or 0, now, CHECK_WRITER, EventKind.STATE_CHANGED,
                         {"from": item.state.value, "to": after.state.value, run_state.RELEASED_KEY: []})
        for kind, details in change_events.field_events(item, after, frozenset({"waiting_on", "wait_condition", "next_check", "wait_until"})):
            event_log.append(self.connection, item.id or 0, now, CHECK_WRITER, kind, details)
        self.items[item.id or 0] = after
        self._records.pop(item.id or 0, None)

    def last_taken_up_by(self, tab_id: str) -> Callable[[float], int | None]:
        """The row the tab had taken up last at a time (unix seconds)."""
        lines = [(written.timestamp(), line.id, line.item_id) for line in event_log.read_of_kind(self.connection, EventKind.STARTED)
                 if line.writer_id == tab_id and (written := parse_time(line.at)) is not None]
        return lambda opened: max(((at, number, item_id) for at, number, item_id in lines if at <= opened), default=(0, 0, None))[2]

    def set_wait_until(self, item: Item, now: str, writer: Writer, wait_until: str | None, extra: Mapping[str, Any] | None = None) -> None:
        """Write `wait_until` of the row, `extra` being what else the line keeps."""
        after = item.with_changes(wait_until=wait_until, updated_at=now)
        item_rows.replace(self.connection, after)
        event_log.append(self.connection, item.id or 0, now, writer, EventKind.FIELDS_CHANGED,
                         {"wait_until": {"from": item.wait_until, "to": wait_until}, **(extra or {})})
        self.items[item.id or 0] = after
        self._records.pop(item.id or 0, None)

    def set_run_at(self, item: Item, now: str, writer: Writer, run_at: str | None, reason: Mapping[str, Any] | None = None) -> Item:
        """Write `run_at` of the row, with why it went in on the same line of the record (`rules/run_reason.py`)."""
        after = item.with_changes(run_at=run_at, updated_at=now)
        item_rows.replace(self.connection, after)
        why = {run_reason.REASON_KEY: dict(reason)} if reason else {}
        # the words of a tab that puts the row in on them lift a wait the operator holds it in; the words one takes it out on stop it as theirs do
        words = writer_words(writer) if writer.operator_said else {}
        event_log.append(self.connection, item.id or 0, now, writer, EventKind.FIELDS_CHANGED,
                         {"run_at": {"from": item.run_at, "to": run_at}, **why, **words})
        self.items[item.id or 0] = after
        self._records.pop(item.id or 0, None)
        return after


# What brings a row the press takes (put away, or provisional) into a state it can be run from, inside the press's transaction: `(connection, now, writer, item_id)`
# → the notices that owes. It raises `Refused` for a row that may not be brought, and what it had written for that row is undone.
BringIn = Callable[[sqlite3.Connection, str, Writer, int], Sequence[Notice]]


def press(database: DeckDatabase, writer: Writer, item_ids: Sequence[int], bring_in: BringIn, at_work: AtWork) -> PutIn:
    """Put the rows into the run on the operator's press. → the rows put in, the ones refused each with its code, and the holders to tell now (the rows
    whose waits are over; the rest are told when theirs end). A row put away for `someday` and a provisional one are brought in by `bring_in` first. A row
    that was started and that nobody has in hand goes in again, and its holder is told once more."""
    now = database.now()
    moment = parse_time(now)
    refused: list[tuple[int, str]] = []
    notices: list[Notice] = []
    with database.transaction() as connection:
        board = _Board(connection)
        taken: list[int] = []
        for item_id in dict.fromkeys(item_ids):
            item = board.items.get(item_id) if item_id in board.shown else None
            if item is None:
                refused.append((item_id, "not_found"))
                continue
            back = proposal_rows.live_back_to(connection, item_id) if item.state is State.PROVISIONAL else None
            # a provisional row is judged as the row the press brings back
            judged = item.with_changes(state=State(back)) if back else item
            in_hand = moment is None or board.stuck_and_in_hand(judged, moment, at_work)[1]
            code = run_state.press_refusal(item, board.links, State(back) if back else None, in_hand=in_hand)
            if code is None and item.state in (State.SOMEDAY, State.PROVISIONAL):
                connection.execute("SAVEPOINT press_row")
                try:
                    notices += bring_in(connection, now, writer, item_id)
                except Refused as error:
                    connection.execute("ROLLBACK TO press_row")
                    code = error.codes[0]
                finally:
                    connection.execute("RELEASE press_row")
            if code is None:
                taken.append(item_id)
            else:
                refused.append((item_id, code))
        # the rows are read again: bringing one in wrote it
        reasons = {item_id: run_reason.by_screen() for item_id in taken}
        calls, replacements = _put_in(connection, _Board(connection), now, writer, reasons, run_state.TAB_RUNNABLE_STATES)
    return PutIn(tuple(taken), tuple(refused), calls, replacements, tuple(notices))


def add(database: DeckDatabase, writer: Writer, item_ids: Sequence[int]) -> PutIn:
    """Put rows into the run for a tab, each judged on its own: the tab's tier holds the row or asked for it (`run_not_yours`), the row can be run
    (`not_runnable:<state>`, `already_running`), and there are grounds for it (`run_needs_operator_words`): words of the operator's the write carries that ask
    for work, their making or giving of the row on the screen, or the row being needed first by a row in the run. A row the operator stopped goes back only on
    such words (`run_stopped_by_operator`). Words that ask for nothing are no grounds, and a row with no other ground is refused `run_words_not_a_request`.
    → as `press`; the tier of the writer is not among the holders to tell, which has the row in hand, and its telling is written down all the same so that
    the patrol looks after the row."""
    unasked = writer.operator_said is not None and not reads_as_a_request(writer.operator_said)
    if unasked:
        writer = writer.with_operator_said(None)
    now = database.now()
    with database.transaction() as connection:
        board = _Board(connection)
        codes: dict[int, str | None] = {}
        for item_id in dict.fromkeys(item_ids):
            item = board.items.get(item_id) if item_id in board.shown else None
            if item is None:
                codes[item_id] = "not_found"
            elif not board.is_held_or_asked_by(item, writer):
                codes[item_id] = "run_not_yours"
            else:
                codes[item_id] = run_state.refusal(item, board.links, run_state.TAB_RUNNABLE_STATES)
        candidates = [item_id for item_id, code in codes.items() if code is None]
        stopped = {item_id for item_id in candidates if board.stopped_by_operator(item_id) or board.is_stopped_on_words(board.items[item_id])}
        in_run = [item_id for item_id, item in board.items.items() if run_state.is_in_run(item)]
        grounded = run_state.grounded_adds(
            candidates, on_words=writer.answers_for_human, given_on_screen=[item_id for item_id in candidates if board.given_on_screen(item_id)],
            in_run=in_run, stopped=stopped, links=board.links)
        for item_id in candidates:
            if item_id not in grounded:
                codes[item_id] = ("run_words_not_a_request" if unasked else
                                  "run_stopped_by_operator" if item_id in stopped else "run_needs_operator_words")
        taken = [item_id for item_id in candidates if item_id in grounded]
        carried = Words(writer.operator_said, writer.operator_said_at) if writer.operator_said else None
        roots = {*in_run, *taken}
        reasons = {item_id: run_reason.by_tab(board.record(item_id), carried=carried, needed_by=run_state.needer_in(item_id, roots, board.links))
                   for item_id in taken}
        calls, replacements = _put_in(connection, board, now, writer, reasons, run_state.RUNNABLE_STATES)
    refused = tuple((item_id, code) for item_id, code in codes.items() if code is not None)
    return PutIn(tuple(taken), refused, calls, replacements)


def set_until_within(connection: sqlite3.Connection, now: str, writer: Writer, item_id: int, until: Until, *, to_state: State, waiting_on: str | None) -> None:
    """Write the time the row starts by itself (`wait --until`), inside the transaction of the move into its wait. It is how a row goes into the run later, so
    a row outside the run takes a time only as `add` would take the row: the writer's tier holds it or asked for it, and the write carries words of the
    operator's that ask for work, or the operator made or gave the row on the screen and did not stop it. `waiting_on` is what the same write says."""
    board = _Board(connection)
    item = board.items.get(item_id) if item_id in board.shown else None
    if item is None:
        raise Refused(["not_found"])
    said = writer.operator_said if writer.operator_said and reads_as_a_request(writer.operator_said) else None
    moment = parse_time(now)
    code = None
    if to_state is not State.WAITING:
        code = "until_only_when_waiting"
    elif moment is not None and is_reached(until.time, moment):
        code = "until_passed"
    elif run_state.waits_on_the_operator(item.with_changes(waiting_on=waiting_on or item.waiting_on)):
        code = "until_waits_for_operator"
    elif (refused := run_state.refusal(item.with_changes(run_at=None), board.links, run_state.TAB_RUNNABLE_STATES)) is not None:
        code = refused
    elif item.run_at is None and not board.is_held_or_asked_by(item, writer):
        code = "run_not_yours"
    elif item.run_at is None and said is None:
        if board.stopped_by_operator(item_id):
            code = "run_stopped_by_operator"
        elif not board.given_on_screen(item_id):
            code = "run_needs_operator_words"
    if code is not None:
        raise Refused([code])
    window = {UNTIL_WINDOW_KEY: until.window} if until.window else {}
    board.set_wait_until(item, now, writer, until.time, {**window, **(writer_words(writer) if said else {})})


def drop_until_within(connection: sqlite3.Connection, now: str, writer: Writer, item_id: int) -> None:
    """Take the time off a row the operator holds by writing anew what it waits for."""
    board = _Board(connection)
    item = board.items.get(item_id)
    if item is not None and item.wait_until is not None:
        board.set_wait_until(item, now, writer, None)


# Whether the usage window a row waits for moved its reset on while still at its line: what the line of the write kept, and the time that was kept.
MovedOn = Callable[[Mapping[str, str], str], str | None]


def start_reached(database: DeckDatabase, moved_on: MovedOn) -> tuple[Call, ...]:
    """The look of the patrol at the rows that wait for a time. A row whose time has come has its wait taken off, goes into the run, and its holder is owed
    the word to start, the holder's own wait or not: once, since it then waits for no time. A window that moved on is waited for again."""
    with database.reading() as connection:
        moment = parse_time(database.now())
        if moment is None or not any(item.wait_until and is_reached(item.wait_until, moment) for item in item_rows.list_all(connection)):
            return ()
    now = database.now()
    calls: list[Call] = []
    with database.transaction() as connection:
        board = _Board(connection)
        for item_id in sorted(board.shown):
            item = board.items[item_id]
            if item.state is not State.WAITING or item.wait_until is None or not is_reached(item.wait_until, moment):
                continue
            written = max((line for line in board.record(item_id) if isinstance(line.payload.get("wait_until"), dict) and line.payload["wait_until"].get("to")),
                          key=lambda line: line.id, default=None)
            kept: Mapping[str, Any] = written.payload if written is not None else {}
            if (window := kept.get(UNTIL_WINDOW_KEY)) and (later := moved_on(window, item.wait_until)) is not None:
                board.set_wait_until(item, now, CHECK_WRITER, later, {UNTIL_WINDOW_KEY: window, **{
                    name: kept[name] for name in ("by_tier", "operator_said", SAID_AT_KEY) if name in kept}})
                continue
            board.take_off_wait(item, now)
            item = board.items[item_id]
            if item.run_at is None:
                if run_state.refusal(item, board.links, run_state.TAB_RUNNABLE_STATES) is not None:
                    continue
                said = Words(kept["operator_said"], kept.get(SAID_AT_KEY)) if kept.get("operator_said") else None
                board.set_run_at(item, now, CHECK_WRITER, now, run_reason.by_tab(board.record(item_id), carried=said, needed_by=None))
            if run_state.ready(board.items[item_id], board.links, board.items, run_state.TAB_RUNNABLE_STATES):
                board.note(item_id, now, run_state.TOLD)
                calls.append(Call(item_id, run_state.holder_of(item) or ""))
    return tuple(calls)


def add_taken_up_within(connection: sqlite3.Connection, now: str, writer: Writer, item_id: int) -> None:
    """Put a row a tab takes up into the run when the operator made or gave it on the screen, inside the transaction of the take-up. A row that is in the run
    already, that cannot be run, that a tab made (on the operator's words or not), or that the operator stopped is left as it is."""
    board = _Board(connection)
    item = board.items.get(item_id)
    if (item is not None and run_state.refusal(item, board.links, run_state.TAB_RUNNABLE_STATES) is None and board.given_on_screen(item_id)
            and not board.stopped_by_operator(item_id)):
        board.set_run_at(item, now, writer, now, run_reason.by_tab(board.record(item_id), carried=None, needed_by=None))


# A row Deck frees: its number, the rows whose closing freed it, and the answer of the operator's on one of them (None when there is none).
Freed = tuple[int, Sequence[int], Answer | None]


def add_freed_within(connection: sqlite3.Connection, now: str, freed: Sequence[Freed]) -> None:
    """Put the rows the closing of others freed into the run, inside the transaction that freed them: a row of a tier that the operator made or gave on the
    screen, whose wait was on a row they answered, or that follows a row of the run under the same parent, and that they neither stopped nor are asked about. Its
    holder is told by the notice of the end of the wait (`claim_starts`)."""
    if not freed:
        return
    board = _Board(connection)
    for item_id, ended, answer in freed:
        item = board.items.get(item_id)
        if (item is None or run_state.holder_of(item) is None or run_state.waits_on_the_operator(item)
                or run_state.refusal(item, board.links) is not None or board.stopped_by_operator(item_id)):
            continue
        if board.given_on_screen(item_id):
            reason = run_reason.by_tab(board.record(item_id), carried=None, needed_by=None)
        elif answer is not None:
            reason = run_reason.by_answer(answer.item_id, answer.words, answer.at)
        elif (before := ended_waits.followed_row(item, ended, board.items)) is not None:
            reason = run_reason.by_closed(before, cancelled=board.items[before].state is State.CANCELLED, at=now)
        else:
            continue
        board.set_run_at(item, now, CHECK_WRITER, now, reason)


def left_beside(database: DeckDatabase, closed_id: int, tier: str) -> list[Item]:
    """The rows of `tier` that are not taken up and need nothing more, under the same parent as the row `closed_id`: what its holder may go on with."""
    with database.reading() as connection:
        board = _Board(connection)
        closed = board.items.get(closed_id)
        if closed is None or closed.parent_id is None:
            return []
        return [item for number, item in sorted(board.items.items())
                if number in board.shown and number != closed_id and item.parent_id == closed.parent_id and item.level is Level.TASK
                and item.state is State.TODO and item.assignee == tier and not held_rows.open_needs(number, board.needs, board.items)]


def still_held(database: DeckDatabase, blocker: int, item_ids: Sequence[int]) -> list[int]:
    """The rows of `item_ids` that are held back and that `blocker` may be holding, as the book stands now."""
    moment = parse_time(database.now())
    with database.reading() as connection:
        board = _Board(connection)
        return [item_id for item_id in item_ids if moment is not None and (item := board.items.get(item_id)) is not None
                and board.is_held(item, moment) and blocker in board.holders_below(item)]


def draw_in_within(connection: sqlite3.Connection, now: str) -> None:
    """Put into the run the rows a row of the run needs first (`held_rows.drawn_in`), inside the transaction of the caller. Their holders are told by the
    patrol."""
    _draw_in(_Board(connection), now)


def _draw_in(board: _Board, now: str) -> None:
    found = held_rows.drawn_in(board.items, board.needs, board.shown, board.is_stopped)
    in_run = [item_id for item_id, item in board.items.items() if run_state.is_in_run(item)]
    for item_id in found:
        reason = run_reason.by_tab(board.record(item_id), carried=None, needed_by=run_state.needer_in(item_id, in_run, board.links))
        board.set_run_at(board.items[item_id], now, CHECK_WRITER, now, reason)


def _put_in(connection: sqlite3.Connection, board: _Board, now: str, writer: Writer, reasons: Mapping[int, Mapping[str, Any]],
            told_in: frozenset[State]) -> tuple[tuple[Call, ...], tuple[Notice, ...]]:
    """Mark the rows of `reasons` run, each with its reason, take off the wait of one that waits on somebody but the operator, and write down the telling of
    the ones in a state of `told_in` whose waits are over. → the holders of those that are not the writer's own tier, and the stops still owed that named
    one of the rows, written again for the others."""
    for item_id, reason in reasons.items():
        board.set_run_at(board.items[item_id], now, writer, now, reason)
        item = board.items[item_id]
        if item.state is State.WAITING and not run_state.waits_on_the_operator(item):
            board.take_off_wait(item, now)
    calls: list[Call] = []
    for item_id in reasons:
        item = board.items[item_id]
        if run_state.ready(item, board.links, board.items, told_in):
            board.note(item_id, now, run_state.TOLD)
            holder = run_state.holder_of(item) or ""
            if holder != writer.tier:
                calls.append(Call(item_id, holder))
    return tuple(calls), tuple(_withdraw_stops(connection, now, set(reasons)))


def stop(database: DeckDatabase, writer: Writer, item_ids: Sequence[int]) -> Stopped:
    """Take the rows that are not done out of the run, and withdraw the notices still owed that would start them."""
    now = database.now()
    with database.transaction() as connection:
        return stop_within(connection, now, writer, item_ids)


def stop_within(connection: sqlite3.Connection, now: str, writer: Writer, item_ids: Sequence[int]) -> Stopped:
    """`stop` inside a transaction the caller holds (a row put away leaves the run in the same write)."""
    stopped: list[int] = []
    working: list[Call] = []
    queued: list[Call] = []
    board = _Board(connection)
    for item_id in dict.fromkeys(item_ids):
        item = board.items.get(item_id) if item_id in board.shown else None
        if item is None or item.run_at is None or item.state is State.DONE:
            continue
        found = board.trace(item, parse_time(now))
        tier = run_state.holder_of(item)
        if tier is not None and item.state not in CLOSED_STATES:
            if item.state is State.DOING or found.taken_up:
                working.append(Call(item_id, tier))
            elif found.told is not None:
                queued.append(Call(item_id, tier))
        board.set_run_at(item, now, writer, None)
        if item.wait_until is not None:  # a row the operator stops does not start at its time either
            board.set_wait_until(board.items[item_id], now, writer, None)
        stopped.append(item_id)
    unsent, replacements = _withdraw_owed(connection, now, set(stopped))
    # a row whose start never reached its holder is not mentioned to it
    queued = [call for call in queued if call.item_id not in unsent]
    return Stopped(tuple(stopped), tuple(working), tuple(queued), tuple(replacements))


def _withdraw_owed(connection: sqlite3.Connection, now: str, stopped: set[int]) -> tuple[set[int], list[Notice]]:
    """Give up the owed notices that would start a stopped row. → the stopped rows whose start was still owed, and those notices written again for the rest."""
    unsent: set[int] = set()
    replacements: list[Notice] = []
    for pending in pending_notice_rows.list_open(connection):
        notice = pending.notice
        if not run_state.asks_to_start(notice):
            continue
        is_list = notice.kind in (NoticeKind.RUN_START, NoticeKind.RUN_NUDGE)
        numbers = run_state.rows_asked_to_start(notice)
        if not stopped & set(numbers):
            continue
        pending_notice_rows.give_up(connection, pending.id, now)
        unsent |= stopped & set(numbers)
        kept = [number for number in numbers if number not in stopped]
        if not is_list:
            replacements.append(run_state.without_start_mark(notice))
        elif kept:
            replacements.append(Notice(notice.kind, notice.to, kept[0], run_state.numbers_detail(kept)))
    return unsent, replacements


def _withdraw_stops(connection: sqlite3.Connection, now: str, pressed: set[int]) -> list[Notice]:
    """Give up the owed stop notices that name a row pressed again (sent later, they would stop it). → those notices written again for the other rows."""
    replacements: list[Notice] = []
    for pending in pending_notice_rows.list_open(connection):
        notice = pending.notice
        if notice.kind is not NoticeKind.RUN_STOP:
            continue
        working, queued = run_state.stop_numbers(notice.detail)
        if not pressed & {*working, *queued}:
            continue
        pending_notice_rows.give_up(connection, pending.id, now)
        working, queued = ([number for number in numbers if number not in pressed] for numbers in (working, queued))
        if working or queued:
            replacements.append(Notice(notice.kind, notice.to, (working or queued)[0], run_state.stop_detail(working, queued)))
    return replacements


def claim_starts(database: DeckDatabase, notices: Sequence[Notice]) -> list[Notice]:
    """The notices about to be kept, with what the run adds to them: an `unblocked` or `answered` of a run row that may go on also says to start it (and
    is written down as the telling), and an `unblocked` whose row was already told so since its wait ended is left out, unless it says that Deck took
    the wait off the row: that one goes without the word to start."""
    if not any(notice.kind in (NoticeKind.UNBLOCKED, NoticeKind.ANSWERED) for notice in notices):
        return list(notices)
    now = database.now()
    claimed: list[Notice] = []
    with database.transaction() as connection:
        board = _Board(connection)
        for notice in notices:
            item = board.items.get(notice.item_id)
            if (notice.kind not in (NoticeKind.UNBLOCKED, NoticeKind.ANSWERED) or item is None
                    or not run_state.may_go_on(item, board.links, board.items)
                    # the operator holds it in its wait: it hears that what it needs is closed, with no word to start
                    or (notice.kind is NoticeKind.UNBLOCKED and board.is_stopped_on_words(item))):
                claimed.append(notice)
            elif notice.kind is NoticeKind.ANSWERED or board.trace(item, parse_time(now)).told is None:
                board.note(notice.item_id, now, run_state.TOLD)
                claimed.append(run_state.with_start_mark(notice))
            elif is_release(notice):
                claimed.append(notice)
    return claimed


def patrol(database: DeckDatabase, look: TabLook, seats: Seats = Seats()) -> Patrolled:
    """Look at the run of a book. The rows a row of the run needs first are drawn into it. Then the run rows that nothing in the book holds back: the ones
    to be started that nobody told are told, the ones left are told again at growing intervals counted from when the word before arrived, and marked
    stuck once the first telling again is `nudge_clock.STUCK_AFTER` old. A row being worked on is told no start: it is told again once its tabs stopped,
    or, while they are at work on something else, once nothing was written on it for `nudge_clock.UNWRITTEN_AFTER`. Nothing is told to a tab that cannot
    take a word, nor about a row a tab of another machine holds.

    Then the rows a line holds back (`_look_at_held`).

    The tabs are read with the book free, since that reads processes and conversation records; what was read then decides inside one transaction, and a
    row written on in between is left to the next look."""
    with database.reading() as connection:
        if not any(item.run_at is not None and item.state in run_state.TAB_RUNNABLE_STATES for item in item_rows.list_all(connection)):
            return Patrolled()
        moment = parse_time(database.now())
        board = _Board(connection)
        to_read = board.to_read(moment) if moment is not None else {}
        tabs = {tab for row in to_read.values() for tab in row.tabs} | board.tabs_of_held()
        needed = {item_id for numbers in board.needs.values() for item_id in numbers}
        tiers = {tier for item_id, item in board.items.items()
                 if (item.run_at is not None or item_id in needed) and item.state in run_state.TAB_RUNNABLE_STATES and (tier := run_state.holder_of(item))}
    works = {tab: look(tab) for tab in sorted(tabs)}
    recipients = {tab for tier in sorted(tiers) if (tab := seats.tab_of(tier)) is not None}
    looks = _Looks(works, {tab: seats.stop_of(tab) for tab in sorted(tabs | recipients)},
                   {tab: seats.children_of(tab) for tab, work in works.items() if work.working})
    now = database.now()
    moment = parse_time(now)
    if moment is None:
        return Patrolled()
    with database.transaction() as connection:
        board = _Board(connection)
        _draw_in(board, now)
        owed = board.owed()
        found = _look_at_ready(board, now, moment, to_read, looks, seats, owed)
        blocked, held_stuck, held_unknown = _look_at_held(board, now, moment, looks, seats, owed)
    return Patrolled(found.to_start, found.to_nudge, (*found.stuck, *held_stuck), tuple(blocked), (*found.unknown, *held_unknown))


def _look_at_ready(board: _Board, now: str, moment: datetime, to_read: Mapping[int, _ToRead], looks: _Looks, seats: Seats, owed: _Owed) -> Patrolled:
    """The look at the run rows that nothing in the book holds back."""
    to_start: list[Call] = []
    to_nudge: list[Call] = []
    stuck: list[int] = []
    unknown: list[int] = []
    tended = _Tended(board, looks)
    for item_id in sorted(board.shown):
        item = board.items[item_id]
        if not run_state.ready(item, board.links, board.items, run_state.TAB_RUNNABLE_STATES) or board.is_stopped_on_words(item):
            continue
        doing = item.state is State.DOING
        read = to_read.get(item_id) if doing else None
        if doing and (read is None or read.last_line != board.last_line(item_id)):
            continue
        record = board.record(item_id)
        if pending_notice_service.refused_since_put_in(record):
            continue
        taker = run_state.last_taker(record) if doing else None
        if looks.is_unknown(taker):
            unknown.append(item_id)
            continue
        holder = run_state.holder_of(item) or ""
        if looks.is_stopped(taker) or looks.is_stopped(seats.tab_of(holder)):
            continue
        found = board.trace(item, moment)
        call = Call(item_id, holder)
        if read is not None:
            work = run_state.together(looks.works[tab] for tab in read.tabs)
            if work.working:
                written = run_state.last_write(record)
                if tended(item_id, read.tabs) or written is None or not nudge_clock.is_older(written, nudge_clock.UNWRITTEN_AFTER, moment):
                    if found.nudged is not None:
                        board.note(item_id, now, run_state.MOVED)
                elif _is_owed_unwritten(record, written.id, moment, item_id in owed.starts):
                    board.note(item_id, now, run_state.NUDGED_UNWRITTEN)
                    to_nudge.append(call)
                continue
            if found.nudged is None and work.recent:
                continue
        elif found.told is None:
            if not found.known:
                board.note(item_id, now, run_state.TOLD)
                to_start.append(call)
            continue
        elif found.worked:
            continue
        if found.since is None:
            continue
        is_owed = item_id in owed.starts
        if found.nudges and found.stuck is None:
            first = run_state.arrived_at(record, found.nudges[0], owed=is_owed)
            if first is not None and moment - first >= nudge_clock.STUCK_AFTER:
                board.note(item_id, now, run_state.STUCK)
                stuck.append(item_id)
        last = run_state.arrived_at(record, found.nudged or found.since, owed=is_owed)
        if last is not None and moment - last >= nudge_clock.interval_after(len(found.nudges)):
            board.note(item_id, now, run_state.NUDGED)
            to_nudge.append(call)
    return Patrolled(tuple(to_start), tuple(to_nudge), tuple(stuck), unknown=tuple(unknown))


def _is_owed_unwritten(record: Sequence[Event], written: int, moment: datetime, owed: bool) -> bool:
    """Whether a row nothing is written on since the line `written`, held by a tab at work, is to be named now: at once the first time, then at the last
    interval from when the word before arrived."""
    told = run_state.said_of_run(record, run_state.NUDGED_UNWRITTEN, written)
    if not told:
        return not owed
    last = run_state.arrived_at(record, told[-1], owed=owed)
    return last is not None and moment - last >= nudge_clock.INTERVALS[-1]


class _Tended:
    """Whether a child at work of one of the tabs of a row works on that row; each tab's children are matched once."""

    def __init__(self, board: _Board, looks: _Looks) -> None:
        self._board = board
        self._looks = looks
        self._book = book_name_of(board.connection)
        self._rows: dict[str, set[int]] = {}

    def __call__(self, item_id: int, tabs: Collection[str]) -> bool:
        return any(item_id in self._of(tab) for tab in tabs)

    def _of(self, tab_id: str) -> set[int]:
        if tab_id not in self._rows:
            children = self._looks.children.get(tab_id, ())
            taken = self._board.last_taken_up_by(tab_id) if any(child.working and not child.rows for child in children) else lambda opened: None
            self._rows[tab_id] = run_state.rows_children_work_on(self._book, children, taken)
        return self._rows[tab_id]


def _look_at_held(board: _Board, now: str, moment: datetime, looks: _Looks, seats: Seats, owed: _Owed) -> tuple[list[Notice], list[int], list[int]]:
    """Look at the rows of the run that a line holds back: once the row that holds one has stood for `NUDGE_AFTER`, write that it is told, and
    `nudge_clock.STUCK_AFTER` after the word arrived that the held row is stuck. While the row in the way is outside the run (a row of the run is told
    again of itself), the word goes again at growing intervals. A row being worked on, held or holding, counts only while its tabs do not: answering or
    with work still to come, and before anything is told, having just replied. → the notices owed (`_blocked_notices`), the rows found stuck, and the
    rows a tab of another machine holds."""

    def moves(item_id: int, told: bool) -> bool:
        if board.items[item_id].state is not State.DOING:
            return False
        work = run_state.together(looks.works.get(tab, run_state.TabWork()) for tab in run_state.taken_up_by(board.record(item_id)))
        return work.working or (not told and work.recent)

    def is_unknown(item_id: int) -> bool:
        return board.items[item_id].state is State.DOING and looks.is_unknown(run_state.last_taker(board.record(item_id)))

    newly: dict[int, list[int]] = {}
    again: dict[int, list[int]] = {}
    stuck: list[int] = []
    unknown: list[int] = []
    for item_id in sorted(board.shown):
        item = board.items[item_id]
        if not board.is_held(item, moment) or looks.is_stopped(seats.tab_of(run_state.holder_of(item) or "")):
            continue
        record = board.record(item_id)
        for blocker in board.holders_below(item):
            since = board.stood_since(blocker, moment)
            if since is None:
                continue
            told = held_rows.marks(record, held_rows.TOLD, blocker, max(since, held_rows.last_put_in(record)))
            if is_unknown(item_id) or is_unknown(blocker):
                unknown.append(item_id)
                break
            if moves(blocker, bool(told)) or moves(item_id, bool(told)):
                continue
            if not told:
                board.note(item_id, now, held_rows.TOLD, blocker=blocker)
                newly.setdefault(blocker, []).append(item_id)
                continue
            is_owed = (blocker, item_id) in owed.blocked
            first = run_state.arrived_at(record, told[0], owed=is_owed)
            if first is not None and moment - first >= nudge_clock.STUCK_AFTER and held_rows.mark(record, held_rows.STUCK, blocker, told[0].id) is None:
                board.note(item_id, now, held_rows.STUCK, blocker=blocker)
                stuck.append(item_id)
            if run_state.is_in_run(board.items[blocker]) or board.is_stopped(blocker):
                continue
            last = run_state.arrived_at(record, told[-1], owed=is_owed)
            if last is not None and moment - last >= nudge_clock.interval_after(len(told)):
                board.note(item_id, now, held_rows.TOLD, blocker=blocker)
                again.setdefault(blocker, []).append(item_id)
    notices = _blocked_notices(board, newly, again)
    return [notice for notice in notices if not looks.is_stopped(seats.tab_of(notice.to))], stuck, unknown


def _blocked_notices(board: _Board, newly: Mapping[int, Sequence[int]], again: Mapping[int, Sequence[int]]) -> list[Notice]:
    """One notice for each tier and each row that holds others: to the tier of that row, to the tiers of the held rows and, the first time a row is held
    (`newly`, the rows by the row that holds them; `again` the ones told before), to the owners of their projects, those marked as holding none of them."""
    notices: list[Notice] = []
    for blocker in dict.fromkeys((*newly, *again)):
        item_ids = sorted({*newly.get(blocker, ()), *again.get(blocker, ())})
        rows = [board.items[item_id] for item_id in item_ids]
        holders = [tier for row in (board.items[blocker], *rows) if (tier := run_state.holder_of(row)) is not None]
        owners = [tier for item_id in newly.get(blocker, ())
                  if (tier := board.project_owner(board.items[item_id])) is not None and tier not in holders]
        notices += [Notice(NoticeKind.RUN_BLOCKED, tier, blocker, run_state.blocked_detail(item_ids, holds=tier in holders))
                    for tier in dict.fromkeys((*holders, *owners))]
    return notices


def screen_fields(database: DeckDatabase, item_ids: Sequence[int], at_work: AtWork, seats: Seats = Seats()) -> dict[int, dict[str, Any]]:
    """`{run, in_hand}` of each row named, by number: the `run` field (`rules/run_state.py` `run_field`) and whether somebody has the row in hand. A row of
    the run whose tab cannot take a word is stuck and says why, read now: nothing is written for it."""
    moment: datetime | None = parse_time(database.now())
    if not item_ids or moment is None:
        return {}
    with database.reading() as connection:
        # the records and what was seen are the book's alone to say: read again only once it has changed
        kept = kept_of(connection)
        board = _Board(connection, None if kept is None else kept.setdefault("run_records", {}))
        seen = None if kept is None else kept.get("seen_lines")
        if seen is None:
            seen = seen_lines(event_log.read_review_lines(connection))
            if kept is not None:
                kept["seen_lines"] = seen
        fields: dict[int, dict[str, Any]] = {}
        for item_id in item_ids:
            item = board.items.get(item_id)
            if item is None:
                continue
            stuck, in_hand, blocker = board.stuck_and_in_hand(item, moment, at_work)
            stop = _stop_of_row(board, item, seats)
            run = run_state.run_field(item, board.record(item_id), seen, moment, is_stuck=stuck or stop is not None, blocker=blocker, stop=stop)
            fields[item_id] = {"run": run, "in_hand": in_hand}
    return fields


def _stop_of_row(board: _Board, item: Item, seats: Seats) -> str | None:
    """Why the tab that holds the row of the run cannot take a word now: the one that took it up, for a row being worked on, or the one a word to its tier
    reaches; None for a row that is not one of a tier going on (closed, not in the run, on the operator's turn or held by them)."""
    holder = run_state.holder_of(item)
    if (holder is None or item.run_at is None or item.state not in run_state.TAB_RUNNABLE_STATES or run_state.waits_on_the_operator(item)
            or item.wait_until is not None or board.is_stopped_on_words(item)):
        return None
    if pending_notice_service.refused_since_put_in(board.record(item.id or 0)):
        return pending_notice_service.PEER_ACCOUNT
    taker = run_state.last_taker(board.record(item.id or 0)) if item.state is State.DOING else None
    return next((stop for tab in (taker, seats.tab_of(holder)) if tab is not None and (stop := seats.stop_of(tab)) is not None), None)
