"""What the run is worked out from, with nothing read or written: why a row cannot be run, which rows a tab may put in, whether a run row may be started, what the
record says its holder was already told, the words a notice of the run carries in its detail, and the `run` field of a row as the screen reads it. The only column of
a run is `items.run_at` (the time the row was put in: run pressed on the screen, or added by a tab for a request made in a conversation); everything else, which of
the two it was among it, is read from the record. Used by `service/run_service.py` and `doors/notice_sender.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Collection, Mapping, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.notice import Notice
from backend.deck.rules.dates import parse_time
from backend.deck.rules.done_news import DONE_NEWS_DAYS, closing_line
from backend.deck.rules.prerequisites import holds_back
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, EventKind, Level, LinkKind, NoticeKind, State, WriterKind
from backend.deck.writer import CHECK_WRITER_ID

# How long a row that may start stays untaken before its holder is told once more, and again before it is shown as stuck. Two passes of the ten-minute
# patrol: a woken tab reads its startup files and hands rows to child tabs before it writes `start`. Not measured yet.
NUDGE_AFTER = timedelta(minutes=20)

# The payload key of the lines Deck writes about a run (lines of kind `patrolled`), and the words it holds.
RUN_KEY = "run"
TOLD = "told"
NUDGED = "nudged"
STUCK = "stuck"

# The states a row is run from by the operator's screen, and by a tab (which also adds the row it is already working on).
RUNNABLE_STATES = frozenset({State.TODO, State.WAITING})
TAB_RUNNABLE_STATES = RUNNABLE_STATES | {State.DOING}
# Who put a row into the run (`by` of its `run` field).
BY_SCREEN = "screen"
BY_TALK = "talk"

# The end of the detail of an `unblocked` or `answered` notice that also tells its holder to start (it crosses to the other machine with the detail).
_START_MARK = "\x1frun"
# What keeps the two lists of a stop apart in the detail of its notice.
_STOP_SEPARATOR = ";"
_NUMBER_SEPARATOR = ","


@dataclass(frozen=True, slots=True)
class Trace:
    """What the record of a run row says since the last thing that made it wait ended (or since run was pressed): the line that told its holder to start,
    the one that told it again, the one that found it stuck (each None when there is none), whether a tab wrote on the row after being told, and whether the
    work was taken up at any time since the press."""

    told: Event | None = None
    nudged: Event | None = None
    stuck: Event | None = None
    worked: bool = False
    taken_up: bool = False


def holder_of(item: Item) -> str | None:
    """The tier that runs the row, None for the operator, nobody or a person (no tab is told). A tier id is `<agent>:<tier>` (`doors/tier_id.py`)."""
    agent, separator, tier = (item.assignee or "").partition(":")
    return item.assignee if agent and separator and tier else None


def waits_on_the_operator(item: Item) -> bool:
    return (item.waiting_on or "").strip().lower() == OPERATOR


def _needs(item: Item, links: Sequence[Link]) -> list[Link]:
    return [link for link in links if link.kind is LinkKind.DEPENDS and link.item_id == item.id]


def refusal(item: Item, links: Sequence[Link], states: Collection[State] = RUNNABLE_STATES) -> str | None:
    """The code the run of `item` is refused with, None when it may be run from one of `states`."""
    if item.run_at is not None:
        return "already_running"
    if item.level is not Level.TASK or item.state not in states:
        return f"not_runnable:{item.state.value}"
    # an end of a wait on another book cannot be seen, so such a row would never start
    if any(link.external_db or link.other_id is None for link in _needs(item, links)):
        return "not_runnable:other_book"
    return None


def press_refusal(item: Item, links: Sequence[Link], back_to: State | None = None) -> str | None:
    """The code the operator's press of `item` is refused with, None when it goes. The press also takes a row put away for `someday` and a provisional one (put back
    from `back_to`, when it was): the row is judged in the state the press brings it to."""
    if item.level is Level.TASK and item.state is State.PROVISIONAL:
        item = item.with_changes(state=back_to or State.TODO)
    if item.level is Level.TASK and item.state is State.SOMEDAY:
        item = item.with_changes(state=State.TODO, run_at=None)
    return refusal(item, links)


def is_in_run(item: Item) -> bool:
    """Whether the row is in the run, and neither closed nor put away."""
    return item.run_at is not None and item.state not in CLOSED_STATES | {State.SOMEDAY}


def needed_first(roots: Collection[int], links: Sequence[Link]) -> set[int]:
    """The numbers of the rows the rows `roots` need first, directly or through others (a row of another book is not followed)."""
    needs: dict[int, list[int]] = {}
    for link in links:
        if link.kind is LinkKind.DEPENDS and link.other_id is not None:
            needs.setdefault(link.item_id, []).append(link.other_id)
    found: set[int] = set()
    pending = list(roots)
    while pending:
        for other_id in needs.get(pending.pop(), ()):
            if other_id not in found:
                found.add(other_id)
                pending.append(other_id)
    return found


def stopped_by_operator(events: Sequence[Event]) -> bool:
    """Whether the last line that wrote `run_at` of the record is the operator taking the row out of the run."""
    last = max((line for line in events if isinstance(line.payload.get("run_at"), dict)), key=lambda line: line.id, default=None)
    return last is not None and not last.payload["run_at"].get("to") and last.writer_kind is WriterKind.HUMAN


def grounded_adds(candidates: Collection[int], *, on_words: bool, asked_by_operator: Collection[int], in_run: Collection[int],
                  stopped: Collection[int], links: Sequence[Link]) -> set[int]:
    """The rows of `candidates` a tab may put into the run: all of them when its write carries the operator's words (`on_words`); else, of the ones the operator
    did not stop (`stopped`), those the record says the operator asked for (`asked_by_operator`) and those needed first by them or by a row in the run already
    (`in_run`)."""
    if on_words:
        return set(candidates)
    free = set(candidates) - set(stopped)
    asked = free & set(asked_by_operator)
    return asked | (free & needed_first({*asked, *in_run}, links))


def may_go_on(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item]) -> bool:
    """Whether the holder of the run row may be told to go on with it: it is open, waits neither on the operator nor on a row."""
    return (item.run_at is not None and item.level is Level.TASK and item.state not in CLOSED_STATES and holder_of(item) is not None
            and not waits_on_the_operator(item) and not holds_back(item, links, items_by_id))


def waits_outside(item: Item, links: Sequence[Link]) -> bool:
    """Whether the row waits for a person or an event outside Deck: it is waiting, not on the operator, and needs no row."""
    return item.state is State.WAITING and not waits_on_the_operator(item) and not _needs(item, links)


def ready(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item]) -> bool:
    """Whether the run row can be started now and has not been."""
    return item.state in RUNNABLE_STATES and may_go_on(item, links, items_by_id) and not waits_outside(item, links)


def _latest(lines: Sequence[Event], word: str, after: int) -> Event | None:
    return max((line for line in lines if line.kind is EventKind.PATROLLED and line.payload.get(RUN_KEY) == word and line.id > after),
               key=lambda line: line.id, default=None)


def _moved_to(line: Event, states: Collection[State]) -> bool:
    return line.kind is EventKind.STATE_CHANGED and line.payload.get("to") in {state.value for state in states}


def _is_work(line: Event) -> bool:
    """Whether the line is something a tab wrote about the row itself (not Deck's own look, not the note that a wait ended)."""
    return line.writer_kind is WriterKind.TAB and line.writer_id != CHECK_WRITER_ID and line.kind is not EventKind.DEPENDENCY_RESOLVED


def _put_in_line(events: Sequence[Event]) -> Event | None:
    """The last line of the record that put the row into the run."""
    return max((line for line in events if isinstance(line.payload.get("run_at"), dict) and line.payload["run_at"].get("to")),
               key=lambda line: line.id, default=None)


def trace(events: Sequence[Event], prerequisite_events: Sequence[Sequence[Event]]) -> Trace:
    """The `Trace` of a row from its record (`events`) and the records of the rows it needs."""
    put_in = _put_in_line(events)
    pressed = put_in.id if put_in else 0
    floor = max([pressed, *(line.id for record in prerequisite_events for line in record if _moved_to(line, CLOSED_STATES))])
    told = _latest(events, TOLD, floor)
    nudged = _latest(events, NUDGED, told.id) if told else None
    stuck = _latest(events, STUCK, nudged.id) if nudged else None
    return Trace(told, nudged, stuck,
                 worked=told is not None and any(_is_work(line) and line.id > told.id for line in events),
                 taken_up=any(line.id > pressed and (line.kind is EventKind.STARTED or _moved_to(line, (State.DOING,))) for line in events))


def is_due(line: Event, now: datetime) -> bool:
    """Whether `NUDGE_AFTER` has passed since `line` was written."""
    written = parse_time(line.at)
    return written is not None and now - written >= NUDGE_AFTER


def run_field(item: Item, events: Sequence[Event], seen_lines: Collection[int], now: datetime, *, is_stuck: bool) -> dict[str, Any] | None:
    """`{at, by, done_event_id, seen, stuck}` of the row, None for a row not in the run (a cancelled one has nothing left to show). `by` is `talk` when a tab put
    the row in and `screen` when the operator did. `done_event_id` is the line the operator marks seen; a row the operator closed themself has none and counts as
    seen, as does one done longer ago than the news of it is kept."""
    if item.run_at is None or item.state in (State.CANCELLED, State.SOMEDAY):
        return None
    done = item.state is State.DONE
    line = closing_line(events) if done else None
    closed_at = parse_time(line.at) if line is not None else None
    seen = done and (line is None or line.id in seen_lines or (closed_at is not None and now - closed_at >= timedelta(days=DONE_NEWS_DAYS)))
    put_in = _put_in_line(events)
    by = BY_TALK if put_in is not None and put_in.writer_kind is WriterKind.TAB else BY_SCREEN
    return {"at": item.run_at, "by": by, "done_event_id": line.id if line is not None else None, "seen": seen, "stuck": is_stuck}


def with_start_mark(notice: Notice) -> Notice:
    return Notice(notice.kind, notice.to, notice.item_id, notice.detail + _START_MARK)


def without_start_mark(notice: Notice) -> Notice:
    return Notice(notice.kind, notice.to, notice.item_id, notice.detail.removesuffix(_START_MARK))


def has_start_mark(notice: Notice) -> bool:
    return notice.detail.endswith(_START_MARK)


def asks_to_start(notice: Notice) -> bool:
    """Whether the notice tells its holder to start or go on with a run row."""
    return notice.kind in (NoticeKind.RUN_START, NoticeKind.RUN_NUDGE) or (notice.kind in (NoticeKind.UNBLOCKED, NoticeKind.ANSWERED) and has_start_mark(notice))


def numbers_detail(item_ids: Sequence[int]) -> str:
    return _NUMBER_SEPARATOR.join(str(item_id) for item_id in item_ids)


def numbers_of(detail: str) -> list[int]:
    return [int(word) for word in detail.split(_NUMBER_SEPARATOR) if word.isdigit()]


def stop_detail(working: Sequence[int], queued: Sequence[int]) -> str:
    """The detail of a stop notice: the rows being worked on, then the ones not begun."""
    return f"{numbers_detail(working)}{_STOP_SEPARATOR}{numbers_detail(queued)}"


def stop_notices(working: Sequence[Any], queued: Sequence[Any]) -> list[Notice]:
    """One stop for each tier that holds rows among `working` and `queued` (each with its `item_id` and `tier`): the rows worked on, then the ones not begun."""
    notices: list[Notice] = []
    for tier in dict.fromkeys(call.tier for call in (*working, *queued)):
        ours = [call.item_id for call in working if call.tier == tier]
        waiting = [call.item_id for call in queued if call.tier == tier]
        notices.append(Notice(NoticeKind.RUN_STOP, tier, (ours or waiting)[0], stop_detail(ours, waiting)))
    return notices


def stop_numbers(detail: str) -> tuple[list[int], list[int]]:
    working, _, queued = detail.partition(_STOP_SEPARATOR)
    return numbers_of(working), numbers_of(queued)
