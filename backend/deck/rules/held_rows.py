"""Which row of the run is held back by a row that nobody moves, and which row that is. The one place it is judged, for the patrol, the screen and the notice
still owed. A held row is a task of the run with a `depends` line that is not met: not taken up, waiting without its holder having put it there since it went
into the run, or being worked on. The row that holds it is found by going down its lines through every row that itself needs another, to the first one that no
pass of the patrol moves: one that waits, is put away or provisional, is not taken up outside the run, or is being worked on outside the run. A row that waits
for the operator is already on their screen and is not one. What Deck wrote about it, as lines of the record of the held row, is read here too. Pure. Used by
`service/run_service.py`.
"""
from __future__ import annotations

from typing import Mapping, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.rules import run_state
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
            and run_state.holder_of(item) is not None and not run_state.waits_on_the_operator(item)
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
        elif row.state is State.WAITING or row.run_at is None:
            found.append(number)
    return sorted(found)


def put_to_wait_by_holder(item: Item, record: Sequence[Event]) -> bool:
    """Whether the row waits and a tab put it to wait, or said why, since it last went into the run."""
    if item.state is not State.WAITING:
        return False
    put_in = last_put_in(record)
    return any(line.id > put_in and line.writer_kind is WriterKind.TAB and line.writer_id != CHECK_WRITER_ID
               and ((line.kind is EventKind.STATE_CHANGED and line.payload.get("to") == State.WAITING.value)
                    or (line.kind is EventKind.FIELDS_CHANGED and any(name in line.payload for name in _HOLDER_WAIT_FIELDS)))
               for line in record)


def last_put_in(record: Sequence[Event]) -> int:
    """The number of the line that last put the row into the run, 0 when none did."""
    line = run_state.put_in_line(record)
    return line.id if line is not None else 0


def last_move(row: Item, record: Sequence[Event]) -> Event | None:
    """The last line that moved the row `row`, which may hold another: a note of work counts for one being worked on only."""
    notes = row.state is State.DOING
    return next((line for line in reversed(record)
                 if line.kind in _MOVE_KINDS or (notes and line.kind is EventKind.LOGGED)
                 or (line.kind is not EventKind.PATROLLED and any(name in line.payload for name in _MOVE_FIELDS))), None)


def mark(record: Sequence[Event], word: str, blocker: int, after: int) -> Event | None:
    """The line Deck wrote with `word` about `blocker` on the held row, newer than the line `after`."""
    return next((line for line in reversed(record) if line.id > after and line.kind is EventKind.PATROLLED
                 and line.payload.get(run_state.RUN_KEY) == word and line.payload.get(BLOCKER_KEY) == blocker), None)
