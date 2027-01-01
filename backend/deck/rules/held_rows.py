"""Which row of the run is held back by a row that nobody moves, and which row that is. The one place it is judged, for the patrol, the screen and the notice
still owed. A held row is a task of the run with a `depends` line that is not met: not taken up, waiting without its holder having put it there since it went
into the run, or being worked on. The row that holds it is found by going down its lines through every row that itself needs another, to the first one that no
pass of the patrol moves: one that waits, is put away or provisional, is not taken up outside the run, or is being worked on outside the run. A row that waits
for the operator is already on their screen and is not one, and neither is a row that waits for a time: the patrol starts it then. Also which rows a row of the run needs that are drawn into the run. What Deck wrote about a held row, as lines of its record, is read here too. Pure. Used by
`service/run_service.py`.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, Collection, Mapping, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.rules import nudge_clock, run_state
from backend.deck.rules.guest_log import is_guest_line
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, EventKind, Level, LinkKind, State, WriterKind
from backend.deck.writer import CHECK_WRITER_ID

# The words of the lines Deck writes about a held row (under `run_state.RUN_KEY`), each naming the row that holds it under `BLOCKER_KEY`.
TOLD = "blocked_told"
STUCK = "blocked_stuck"
BLOCKER_KEY = "blocker"

# What moves a row that holds another: these kinds of line, and a change of one of these fields. A note of work moves a row being worked on only.
_MOVE_KINDS = frozenset({EventKind.CREATED, EventKind.STATE_CHANGED, EventKind.STARTED, EventKind.ANSWERED, EventKind.ASSIGNEE_CHANGED})
_MOVE_FIELDS = ("waiting_on", "wait_condition", "hold_reason", "run_at")
# What the holder writes to put a row to wait with a reason.
_HOLDER_WAIT_FIELDS = ("waiting_on", "wait_condition", "hold_reason")

# The rows each row needs, by number (lines to another book are not followed).
Needs = Mapping[int, Sequence[int]]


def needs_of(links: Sequence[Link]) -> dict[int, list[int]]:
    found: dict[int, list[int]] = {}
    for link in links:
        if link.kind is LinkKind.DEPENDS and link.other_id is not None:
            found.setdefault(link.item_id, []).append(link.other_id)
    return found


def open_needs(item_id: int, needs: Needs, items_by_id: Mapping[int, Item]) -> list[int]:
    return [number for number in needs.get(item_id, ()) if (row := items_by_id.get(number)) is not None and row.state not in CLOSED_STATES]


def may_be_held(item: Item, needs: Needs, items_by_id: Mapping[int, Item]) -> bool:
    """Whether `item` is a row of the run of a tier that a line holds back, as far as the rows alone say."""
    return (item.run_at is not None and item.level is Level.TASK and item.state in run_state.TAB_RUNNABLE_STATES
            and run_state.holder_of(item) is not None and not run_state.waits_on_the_operator(item) and item.wait_until is None
            and bool(open_needs(item.id or 0, needs, items_by_id)))


def holders_below(item_id: int, needs: Needs, items_by_id: Mapping[int, Item]) -> list[int]:
    """The rows that may be holding `item_id` back, by number. One being worked on holds it only once nobody moves it, which the caller judges."""
    found: list[int] = []
    seen = {item_id}
    pending = open_needs(item_id, needs, items_by_id)
    while pending:
        number = pending.pop()
        if number in seen:
            continue
        seen.add(number)
        row = items_by_id[number]
        if run_state.waits_on_the_operator(row) or row.assignee == OPERATOR:
            continue
        below = open_needs(number, needs, items_by_id)
        if row.state in (State.SOMEDAY, State.PROVISIONAL):
            found.append(number)
        elif below:
            pending += below
        elif row.wait_until is None and (row.state is State.WAITING or row.run_at is None):
            found.append(number)
    return sorted(found)


def drawn_in(items_by_id: Mapping[int, Item], needs: Needs, shown: Collection[int], is_stopped: Callable[[int], bool]) -> list[int]:
    """The rows to draw into the run: not in it, not taken up or being worked on, of a tier, and needed first, directly or through others, by a row of the
    run. A row the operator holds or took out (`is_stopped`) is not drawn, and nothing is drawn through it. A row that waits is not drawn, though what it
    needs is; nothing is drawn through a row put away or provisional."""
    seen = {number for number in shown if run_state.is_in_run(items_by_id[number]) and needs.get(number) and not is_stopped(number)}
    pending = list(seen)
    found: list[int] = []
    while pending:
        for number in needs.get(pending.pop(), ()):
            row = items_by_id.get(number)
            if number in seen or row is None:
                continue
            seen.add(number)
            if row.level is not Level.TASK or row.state in CLOSED_STATES or row.state in (State.SOMEDAY, State.PROVISIONAL) or is_stopped(number):
                continue
            if (number in shown and row.run_at is None and row.state in (State.TODO, State.DOING) and run_state.holder_of(row) is not None
                    and not run_state.waits_on_the_operator(row)):
                found.append(number)
            pending.append(number)
    return sorted(found)


def put_to_wait_by_holder(item: Item, record: Sequence[Event], now: datetime) -> bool:
    """Whether the row waits and a tab put it to wait, or said why, since it last went into the run and within `nudge_clock.MARK_LASTS`."""
    if item.state is not State.WAITING:
        return False
    put_in = last_put_in(record)
    return any(line.id > put_in and not nudge_clock.is_older(line, nudge_clock.MARK_LASTS, now) and line.writer_kind is WriterKind.TAB and line.writer_id != CHECK_WRITER_ID
               and ((line.kind is EventKind.STATE_CHANGED and line.payload.get("to") == State.WAITING.value)
                    or (line.kind is EventKind.FIELDS_CHANGED and any(name in line.payload for name in _HOLDER_WAIT_FIELDS)))
               for line in record)


def last_put_in(record: Sequence[Event]) -> int:
    """The number of the line that last put the row into the run, 0 when none did."""
    line = run_state.put_in_line(record)
    return line.id if line is not None else 0


def last_move(row: Item, record: Sequence[Event]) -> Event | None:
    """The last line that moved the row `row`, which may hold another: a note of work counts for one being worked on only, and a guest's note not at all."""
    notes = row.state is State.DOING
    return next((line for line in reversed(record)
                 if line.kind in _MOVE_KINDS or (notes and line.kind is EventKind.LOGGED and not is_guest_line(line))
                 or (line.kind is not EventKind.PATROLLED and any(name in line.payload for name in _MOVE_FIELDS))), None)


def marks(record: Sequence[Event], word: str, blocker: int, after: int) -> list[Event]:
    """The lines Deck wrote with `word` about `blocker` on the held row, newer than the line `after`, oldest first."""
    return [line for line in run_state.said_of_run(record, word, after) if line.payload.get(BLOCKER_KEY) == blocker]


def mark(record: Sequence[Event], word: str, blocker: int, after: int) -> Event | None:
    """The last of `marks`, None when there is none."""
    found = marks(record, word, blocker, after)
    return found[-1] if found else None
