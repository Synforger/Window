"""Put rows into the run (the operator's press, or a tab's add of what was asked for in a conversation) and take them out (`items.run_at`), and keep, as lines of
the record, when their holders were told to start. Whether a tab is at work now is not in the book: the caller gives it (`AtWork`). Every choice of what to write is made inside one transaction, so a press, the end of a wait and the patrol do not
tell the same row to start twice. Nothing is sent here: the caller sends what it is given. Called by `doors/run_door.py`, `doors/notice_sender.py` and
`service/item_service.py` (a row asked for by the operator goes into the run when it is taken up).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Mapping, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.notice import Notice
from backend.deck.refused import Refused
from backend.deck.rules import run_reason, run_state
from backend.deck.rules.approval_line import Words, asking_tier_of, was_asked_by_operator
from backend.deck.rules.dates import parse_time
from backend.deck.rules.done_news import seen_lines
from backend.deck.store import event_log, item_rows, link_rows, pending_notice_rows, proposal_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import CLOSED_STATES, EventKind, LinkKind, NoticeKind, State
from backend.deck.writer import CHECK_WRITER, Writer


# Whether the tab of this id, or a child of it, is at work now: the light look of the screen and the press.
AtWork = Callable[[str], bool]
# What the tab of this id and its children do, read in full: the look of the patrol, which decides whom to tell again.
TabLook = Callable[[str], run_state.TabWork]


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


class _Board:
    """The rows and lines of a book as one transaction or read sees them."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._records: dict[int, list[Event]] = {}
        self.items: dict[int, Item] = {item.id or 0: item for item in item_rows.list_all(connection)}
        #: The numbers of the rows a list shows (a hidden row is read only as something another row needs).
        self.shown = frozenset(self.items)
        self.links = link_rows.list_all(connection)
        for link in self.links:
            if link.kind is LinkKind.DEPENDS and link.other_id is not None and link.other_id not in self.items:
                if (hidden := item_rows.get(connection, link.other_id)) is not None:
                    self.items[link.other_id] = hidden

    def record(self, item_id: int) -> list[Event]:
        if item_id not in self._records:
            self._records[item_id] = event_log.read(self._connection, item_id)
        return self._records[item_id]

    def trace(self, item: Item) -> run_state.Trace:
        needed = [link.other_id for link in self.links
                  if link.kind is LinkKind.DEPENDS and link.item_id == item.id and link.other_id is not None]
        return run_state.trace(self.record(item.id or 0), [self.record(other_id) for other_id in needed], doing=item.state is State.DOING)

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
                    and run_state.may_be_told_again(self.trace(item), now)):
                found[item_id] = _ToRead(self.last_line(item_id), frozenset(run_state.taken_up_by(self.record(item_id))))
        return found

    def stuck_and_in_hand(self, item: Item, now: datetime, at_work: AtWork) -> tuple[bool, bool]:
        """`run_state.is_stuck` and `run_state.in_hand` of the row."""
        found = self.trace(item)
        working = self.is_at_work(item.id or 0, at_work)
        stuck = run_state.is_stuck(item, self.links, self.items, found, at_work=working)
        return stuck, run_state.in_hand(item, found, now, stuck=stuck, at_work=working)

    def asked_by_operator(self, item_id: int) -> bool:
        return was_asked_by_operator(self.record(item_id))

    def is_held_or_asked_by(self, item: Item, tier: str | None) -> bool:
        """Whether `tier` holds the row or asked for it."""
        return tier is not None and tier in (run_state.holder_of(item), asking_tier_of(self.record(item.id or 0)))

    def stopped_by_operator(self, item_id: int) -> bool:
        return run_state.stopped_by_operator(self.record(item_id))

    def note(self, item_id: int, now: str, word: str) -> None:
        """Write a line of the run on the row (Deck's own, which is no touch of the row)."""
        event_log.append(self._connection, item_id, now, CHECK_WRITER, EventKind.PATROLLED, {run_state.RUN_KEY: word})
        self._records.pop(item_id, None)

    def set_run_at(self, item: Item, now: str, writer: Writer, run_at: str | None, reason: Mapping[str, Any] | None = None) -> Item:
        """Write `run_at` of the row, with why it went in on the same line of the record (`rules/run_reason.py`)."""
        after = item.with_changes(run_at=run_at, updated_at=now)
        item_rows.replace(self._connection, after)
        why = {run_reason.REASON_KEY: dict(reason)} if reason else {}
        event_log.append(self._connection, item.id or 0, now, writer, EventKind.FIELDS_CHANGED, {"run_at": {"from": item.run_at, "to": run_at}, **why})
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
    (`not_runnable:<state>`, `already_running`), and there are grounds for it (`run_needs_operator_words`): the operator's words the write carries, the record
    saying that the operator asked for the row, or the row being needed first by a row in the run. A row the operator stopped goes back only on their words
    (`run_stopped_by_operator`). → as `press`; the tier of the writer is not among the
    holders to tell, which has the row in hand, and its telling is written down all the same so that the patrol looks after the row."""
    now = database.now()
    with database.transaction() as connection:
        board = _Board(connection)
        codes: dict[int, str | None] = {}
        for item_id in dict.fromkeys(item_ids):
            item = board.items.get(item_id) if item_id in board.shown else None
            if item is None:
                codes[item_id] = "not_found"
            elif not board.is_held_or_asked_by(item, writer.tier):
                codes[item_id] = "run_not_yours"
            else:
                codes[item_id] = run_state.refusal(item, board.links, run_state.TAB_RUNNABLE_STATES)
        candidates = [item_id for item_id, code in codes.items() if code is None]
        stopped = {item_id for item_id in candidates if board.stopped_by_operator(item_id)}
        in_run = [item_id for item_id, item in board.items.items() if run_state.is_in_run(item)]
        grounded = run_state.grounded_adds(
            candidates, on_words=writer.answers_for_human, asked_by_operator=[item_id for item_id in candidates if board.asked_by_operator(item_id)],
            in_run=in_run, stopped=stopped, links=board.links)
        codes.update({item_id: "run_stopped_by_operator" if item_id in stopped else "run_needs_operator_words" for item_id in candidates if item_id not in grounded})
        taken = [item_id for item_id in candidates if item_id in grounded]
        carried = Words(writer.operator_said, writer.operator_said_at) if writer.operator_said else None
        roots = {*in_run, *taken}
        reasons = {item_id: run_reason.by_tab(board.record(item_id), carried=carried, needed_by=run_state.needer_in(item_id, roots, board.links))
                   for item_id in taken}
        calls, replacements = _put_in(connection, board, now, writer, reasons, run_state.RUNNABLE_STATES)
    refused = tuple((item_id, code) for item_id, code in codes.items() if code is not None)
    return PutIn(tuple(taken), refused, calls, replacements)


def add_taken_up_within(connection: sqlite3.Connection, now: str, writer: Writer, item_id: int) -> None:
    """Put a row a tab takes up into the run when the record says the operator asked for it, inside the transaction of the take-up. A row that is in the run
    already, that cannot be run, that nobody but a tab asked for, or that the operator stopped is left as it is."""
    board = _Board(connection)
    item = board.items.get(item_id)
    if (item is not None and run_state.refusal(item, board.links, run_state.TAB_RUNNABLE_STATES) is None and board.asked_by_operator(item_id)
            and not board.stopped_by_operator(item_id)):
        board.set_run_at(item, now, writer, now, run_reason.by_tab(board.record(item_id), carried=None, needed_by=None))


def _put_in(connection: sqlite3.Connection, board: _Board, now: str, writer: Writer, reasons: Mapping[int, Mapping[str, Any]],
            told_in: frozenset[State]) -> tuple[tuple[Call, ...], tuple[Notice, ...]]:
    """Mark the rows of `reasons` run, each with its reason, and write down the telling of the ones in a state of `told_in` whose waits are over. → the holders of those that are not the writer's own tier, and the stops
    still owed that named one of the rows, written again for the others."""
    for item_id, reason in reasons.items():
        board.set_run_at(board.items[item_id], now, writer, now, reason)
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
        found = board.trace(item)
        tier = run_state.holder_of(item)
        if tier is not None and item.state not in CLOSED_STATES:
            if item.state is State.DOING or found.taken_up:
                working.append(Call(item_id, tier))
            elif found.told is not None:
                queued.append(Call(item_id, tier))
        board.set_run_at(item, now, writer, None)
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
        numbers = run_state.numbers_of(notice.detail) if is_list else [notice.item_id]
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
    is written down as the telling), and an `unblocked` whose row was already told so since its wait ended is left out."""
    if not any(notice.kind in (NoticeKind.UNBLOCKED, NoticeKind.ANSWERED) for notice in notices):
        return list(notices)
    now = database.now()
    claimed: list[Notice] = []
    with database.transaction() as connection:
        board = _Board(connection)
        for notice in notices:
            item = board.items.get(notice.item_id)
            if (notice.kind not in (NoticeKind.UNBLOCKED, NoticeKind.ANSWERED) or item is None
                    or not run_state.may_go_on(item, board.links, board.items)):
                claimed.append(notice)
            elif notice.kind is NoticeKind.ANSWERED or board.trace(item).told is None:
                board.note(notice.item_id, now, run_state.TOLD)
                claimed.append(run_state.with_start_mark(notice))
    return claimed


def patrol(database: DeckDatabase, look: TabLook) -> Patrolled:
    """Look at the run rows that nothing in the book holds back: tell the ones to be started that nobody told, tell again the ones left for `NUDGE_AFTER`,
    and mark stuck the ones still left that long after. A row being worked on is told no start: it is told again only `NUDGE_AFTER` after its tabs stopped,
    and once told, only a tab that answers or has work of its own still to come counts as moving again (a tab that just replied does not). Nor is one its
    holder wrote on since it went into the run told a start, as a row a tab took up and put into waiting itself.

    The tabs of the rows being worked on are read with the book free, since that reads processes and conversation records; what was read then decides
    inside one transaction, and a row written on in between is left to the next look."""
    with database.reading() as connection:
        if not any(item.run_at is not None and item.state in run_state.TAB_RUNNABLE_STATES for item in item_rows.list_all(connection)):
            return Patrolled()
        moment = parse_time(database.now())
        to_read = _Board(connection).to_read(moment) if moment is not None else {}
    looks = {tab: look(tab) for tab in sorted({tab for row in to_read.values() for tab in row.tabs})}
    now = database.now()
    moment = parse_time(now)
    to_start: list[Call] = []
    to_nudge: list[Call] = []
    stuck: list[int] = []
    with database.transaction() as connection:
        board = _Board(connection)
        for item_id in sorted(board.shown):
            item = board.items[item_id]
            if moment is None or not run_state.ready(item, board.links, board.items, run_state.TAB_RUNNABLE_STATES):
                continue
            read = to_read.get(item_id)
            if read is not None and read.last_line != board.last_line(item_id):
                continue
            found = board.trace(item)
            call = Call(item_id, run_state.holder_of(item) or "")
            if item.state is State.DOING:
                if read is None:
                    continue
                work = run_state.together(looks[tab] for tab in read.tabs)
                if work.working or (found.nudged is None and work.recent):
                    if found.nudged is not None:
                        board.note(item_id, now, run_state.MOVED)
                    continue
                left_since = found.sign
            elif found.told is None:
                if not found.known:
                    board.note(item_id, now, run_state.TOLD)
                    to_start.append(call)
                continue
            elif found.worked:
                continue
            else:
                left_since = found.told
            if found.nudged is None:
                if left_since is not None and run_state.is_due(left_since, moment):
                    board.note(item_id, now, run_state.NUDGED)
                    to_nudge.append(call)
            elif found.stuck is None and run_state.is_due(found.nudged, moment):
                board.note(item_id, now, run_state.STUCK)
                stuck.append(item_id)
    return Patrolled(tuple(to_start), tuple(to_nudge), tuple(stuck))


def screen_fields(database: DeckDatabase, item_ids: Sequence[int], at_work: AtWork) -> dict[int, dict[str, Any]]:
    """`{run, in_hand}` of each row named, by number: the `run` field (`rules/run_state.py` `run_field`) and whether somebody has the row in hand."""
    moment: datetime | None = parse_time(database.now())
    if not item_ids or moment is None:
        return {}
    with database.reading() as connection:
        board = _Board(connection)
        seen = seen_lines(event_log.read_review_lines(connection))
        fields: dict[int, dict[str, Any]] = {}
        for item_id in item_ids:
            item = board.items.get(item_id)
            if item is None:
                continue
            stuck, in_hand = board.stuck_and_in_hand(item, moment, at_work)
            fields[item_id] = {"run": run_state.run_field(item, board.record(item_id), seen, moment, is_stuck=stuck), "in_hand": in_hand}
    return fields
