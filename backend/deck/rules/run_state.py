"""What the run is worked out from, with nothing read or written: why a row cannot be run, which rows a tab may put in, whether a run row may be started, what the
record says its holder was already told, whether somebody has a started row in hand, the words a notice of the run carries in its detail, and the `run` field of a row as the screen reads it. The only column of
a run is `items.run_at` (the time the row was put in: run pressed on the screen, or added by a tab for a request made in a conversation); everything else, which of
the two it was among it, is read from the record. Used by `service/run_service.py`,
`service/wait_release_service.py` and `doors/notice_sender.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Collection, Iterable, Mapping, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.notice import Notice
from backend.deck.rules.dates import parse_time
from backend.deck.rules.done_news import DONE_NEWS_DAYS, closing_line
from backend.deck.rules.prerequisites import holds_back
from backend.deck.rules.run_reason import REASON_KEY
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, EventKind, Level, LinkKind, NoticeKind, State, WriterKind
from backend.deck.writer import CHECK_WRITER_ID

# How long a row that may start stays untaken before its holder is told once more, and again before it is shown as stuck. Two passes of the ten-minute
# patrol: a woken tab reads its startup files and hands rows to child tabs before it writes `start`. Not measured yet. A row being worked on whose
# conversations are not at work counts as moving for as long after its last sign.
NUDGE_AFTER = timedelta(minutes=20)

# The payload key of the lines Deck writes about a run (lines of kind `patrolled`), and the words it holds.
RUN_KEY = "run"
TOLD = "told"
NUDGED = "nudged"
STUCK = "stuck"
# The key of the line by which Deck takes a wait off a row: what the holder wrote before it was about that wait, not about the work.
RELEASED_KEY = "wait_released"
# The key the same line also carries when the row had no line to what it waited for.
BY_WORDS_KEY = "wait_by_words"
# A look found a conversation of a row being worked on at work again, after the row had been told again: the telling starts over.
MOVED = "moved"

# What a tab writes that says it has the row in hand: these kinds of line, and a change of what the row waits for. A title, a day, a label or a change
# of holder says nothing of the work.
_WORK_KINDS = frozenset({EventKind.STARTED, EventKind.STATE_CHANGED, EventKind.LOGGED, EventKind.ANSWERED})
_WAIT_FIELDS = ("waiting_on", "wait_condition", "hold_reason")

# The states a row is run from by the operator's screen, and by a tab (which also adds the row it is already working on). The patrol looks after, and the
# press tells, the rows of the run in any of the second.
RUNNABLE_STATES = frozenset({State.TODO, State.WAITING})
TAB_RUNNABLE_STATES = RUNNABLE_STATES | {State.DOING}
# The end of the detail of an `unblocked` or `answered` notice that also tells its holder to start (it crosses to the other machine with the detail).
_START_MARK = "\x1frun"
# What keeps the rows of a `run_blocked` apart from the word that its reader holds none of them or the row that holds them.
_WATCHING = ";watching"
# What keeps the two lists of a stop apart in the detail of its notice.
_STOP_SEPARATOR = ";"
_NUMBER_SEPARATOR = ","
# What a list of rows in a detail is followed by when more is said about them (`rules/notices.py` `freed_together`).
_PART_MARK = "\x1e"


@dataclass(frozen=True, slots=True)
class TabWork:
    """What the patrol read of a tab: `working` it answers, runs a command, or has a wake-up or a cron job scheduled; `recent` it did something
    within `NUDGE_AFTER`."""

    working: bool = False
    recent: bool = False


def together(works: Iterable[TabWork]) -> TabWork:
    """What several tabs do, taken as one: working or recent when any of them is."""
    read = list(works)
    return TabWork(working=any(one.working for one in read), recent=any(one.recent for one in read))


@dataclass(frozen=True, slots=True)
class Trace:
    """What the record of a run row says since the last thing that made it wait ended (or since run was pressed): the line that told its holder to start,
    the one that told it again, the one that found it stuck (each None when there is none), whether a tab wrote on the row after being told, and whether the
    work was taken up at any time since the press; `sign` is the last line that shows the row moving (the press, a telling, a piece of work, a look that
    found a conversation of it at work); `known` whether a tab wrote on the row since it went into the run, or since the last row it needs was closed, so that its
    holder has it in view."""

    told: Event | None = None
    nudged: Event | None = None
    stuck: Event | None = None
    worked: bool = False
    taken_up: bool = False
    sign: Event | None = None
    known: bool = False


def holder_of(item: Item) -> str | None:
    """The tier that runs the row, None for the operator, nobody or a person (no tab is told). A tier id is `<agent>:<tier>` (`doors/tier_id.py`)."""
    return tier_named(item.assignee)


def tier_named(word: str | None) -> str | None:
    """`word` when it is a tier id (`<agent>:<tier>`), else None."""
    agent, separator, tier = (word or "").partition(":")
    return word if agent and separator and tier else None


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


def press_refusal(item: Item, links: Sequence[Link], back_to: State | None = None, *, in_hand: bool = True) -> str | None:
    """The code the operator's press of `item` is refused with, None when it goes. The press also takes a row put away for `someday` and a provisional one (put back
    from `back_to`, when it was): the row is judged in the state the press brings it to. A row that was started and that nobody has in hand (`in_hand` false,
    as `in_hand` says) is put in again, so that its holder is told once more."""
    if item.level is Level.TASK and item.state is State.PROVISIONAL:
        item = item.with_changes(state=back_to or State.TODO)
    if item.level is Level.TASK and item.state is State.SOMEDAY:
        item = item.with_changes(state=State.TODO, run_at=None)
    states = RUNNABLE_STATES
    if not in_hand and item.state in TAB_RUNNABLE_STATES:
        item, states = item.with_changes(run_at=None), TAB_RUNNABLE_STATES
    return refusal(item, links, states)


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


def ready(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item], states: Collection[State] = RUNNABLE_STATES) -> bool:
    """Whether the holder of the run row may be told of it now, the row being in one of `states`: by default one that can be started and has not been. A row
    that waits for a person or something outside Deck is one of them: nothing but its holder can find out that the wait is over."""
    return item.state in states and may_go_on(item, links, items_by_id)


def _latest(lines: Sequence[Event], word: str, after: int) -> Event | None:
    return max((line for line in lines if line.kind is EventKind.PATROLLED and line.payload.get(RUN_KEY) == word and line.id > after),
               key=lambda line: line.id, default=None)


def _moved_to(line: Event, states: Collection[State]) -> bool:
    return line.kind is EventKind.STATE_CHANGED and line.payload.get("to") in {state.value for state in states}


def _is_work(line: Event) -> bool:
    """Whether the line is a tab working on the row: taking it up, moving its state, writing down work, recording an answer, or changing what it waits for."""
    if line.writer_kind is not WriterKind.TAB or line.writer_id == CHECK_WRITER_ID:
        return False
    return line.kind in _WORK_KINDS or (line.kind is EventKind.FIELDS_CHANGED and any(name in line.payload for name in _WAIT_FIELDS))


def _last(*lines: Event | None) -> Event | None:
    return max((line for line in lines if line is not None), key=lambda line: line.id, default=None)


def taken_up_by(events: Sequence[Event]) -> set[str]:
    """The tabs that took the row up. A `started` line is written under the id of the tab, and names the conversation it was taken up with, which is a
    tab's id only when the take-up gave one: both are returned, and an id that is no tab's is at work nowhere."""
    return {name for line in events if line.kind is EventKind.STARTED
            for name in (line.writer_id, line.payload.get("session_id")) if isinstance(name, str)}


def put_in_line(events: Sequence[Event]) -> Event | None:
    """The last line of the record that put the row into the run."""
    return max((line for line in events if isinstance(line.payload.get("run_at"), dict) and line.payload["run_at"].get("to")),
               key=lambda line: line.id, default=None)


def reason_of_run(events: Sequence[Event]) -> Mapping[str, Any] | None:
    """The reason (`rules/run_reason.py`) kept on the line that last put the row into the run; None for a line written before it was kept."""
    put_in = put_in_line(events)
    return put_in.payload.get(REASON_KEY) if put_in is not None else None


def needer_in(item_id: int, roots: Collection[int], links: Sequence[Link]) -> int | None:
    """The nearest row of `roots` that needs `item_id` first, directly or through others; None when none does."""
    needed_by: dict[int, list[int]] = {}
    for link in links:
        if link.kind is LinkKind.DEPENDS and link.other_id is not None:
            needed_by.setdefault(link.other_id, []).append(link.item_id)
    seen, layer = {item_id}, [item_id]
    while layer:
        layer = sorted({above for one in layer for above in needed_by.get(one, ()) if above not in seen})
        if found := [above for above in layer if above in roots]:
            return found[0]
        seen.update(layer)
    return None


def trace(events: Sequence[Event], prerequisite_events: Sequence[Sequence[Event]], *, doing: bool = False) -> Trace:
    """The `Trace` of a row from its record (`events`) and the records of the rows it needs. A row that waits to be started is told again once after the
    line that told it to start; a row being worked on (`doing`) is told no start, so what counts is what came after its last sign."""
    put_in = put_in_line(events)
    pressed = put_in.id if put_in else 0
    released = max((line.id for line in events if RELEASED_KEY in line.payload), default=0)
    # a wait by words alone has no prerequisite whose closing could be read: its release is where what made the row wait ended
    by_words = max((line.id for line in events if BY_WORDS_KEY in line.payload), default=0)
    floor = max([pressed, by_words, *(line.id for record in prerequisite_events for line in record if _moved_to(line, CLOSED_STATES))])
    told = _latest(events, TOLD, floor)
    moved = _latest(events, MOVED, floor)
    work = _last(*(line for line in events if _is_work(line)))
    if doing:
        since = _last(told, moved, work)
        nudged = _latest(events, NUDGED, max(floor, since.id if since else 0))
    else:
        nudged = _latest(events, NUDGED, told.id) if told else None
    stuck = _latest(events, STUCK, nudged.id) if nudged else None
    return Trace(told, nudged, stuck,
                 worked=told is not None and work is not None and work.id > max(told.id, released),
                 taken_up=any(line.id > pressed and (line.kind is EventKind.STARTED or _moved_to(line, (State.DOING,))) for line in events),
                 sign=_last(put_in, told, moved, work),
                 known=work is not None and work.id > max(floor, released))


def is_due(line: Event, now: datetime) -> bool:
    """Whether `NUDGE_AFTER` has passed since `line` was written."""
    written = parse_time(line.at)
    return written is not None and now - written >= NUDGE_AFTER


def is_moving(found: Trace, now: datetime, *, at_work: bool) -> bool:
    """Whether a row being worked on is moving: a conversation that took it up, or a child of one, is at work (`at_work`), or its last sign is not yet
    `NUDGE_AFTER` old."""
    return at_work or (found.sign is not None and not is_due(found.sign, now))


def may_be_told_again(found: Trace, now: datetime) -> bool:
    """Whether a look at the tabs of a row being worked on could lead to a line: it was told again (it may be found stuck, or moving again), or its
    last sign is `NUDGE_AFTER` old."""
    return found.nudged is not None or (found.sign is not None and is_due(found.sign, now))


def is_stuck(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item], found: Trace, *, at_work: bool) -> bool:
    """Whether the run row is shown as stuck: told again and still not moving. A row being worked on stops being so while a conversation of it is at work,
    a row not yet started once its holder writes on it."""
    if found.stuck is None or not may_go_on(item, links, items_by_id):
        return False
    if item.state is State.DOING:
        return not at_work
    return item.state in RUNNABLE_STATES and not found.worked


def in_hand(item: Item, found: Trace, now: datetime, *, stuck: bool, at_work: bool) -> bool:
    """Whether a press of the row would add nothing: it is in the run and not stuck, or it is being worked on outside the run and moving."""
    if is_in_run(item):
        return not stuck
    return item.state is State.DOING and is_moving(found, now, at_work=at_work)


def run_field(item: Item, events: Sequence[Event], seen_lines: Collection[int], now: datetime, *, is_stuck: bool,
              blocker: int | None = None) -> dict[str, Any] | None:
    """`{at, done_event_id, seen, stuck, blocker}` of the row, `blocker` being the row that holds it back when that is why it is stuck; None for a row not in the run (a cancelled one has nothing left to show). `done_event_id` is the line the operator marks seen; a row the operator closed themself has none and counts as
    seen, as does one done longer ago than the news of it is kept."""
    if item.run_at is None or item.state in (State.CANCELLED, State.SOMEDAY):
        return None
    done = item.state is State.DONE
    line = closing_line(events) if done else None
    closed_at = parse_time(line.at) if line is not None else None
    seen = done and (line is None or line.id in seen_lines or (closed_at is not None and now - closed_at >= timedelta(days=DONE_NEWS_DAYS)))
    return {"at": item.run_at, "done_event_id": line.id if line is not None else None, "seen": seen, "stuck": is_stuck, "blocker": blocker}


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
    """The rows a detail lists: what stands before the first mark."""
    return [int(word) for word in detail.partition(_PART_MARK)[0].split(_NUMBER_SEPARATOR) if word.isdigit()]


def blocked_detail(item_ids: Sequence[int], *, holds: bool) -> str:
    """The detail of a `run_blocked`: the rows held back; `holds` is whether its reader holds one of them or the row that holds them."""
    return numbers_detail(item_ids) + ("" if holds else _WATCHING)


def blocked_numbers(detail: str) -> list[int]:
    return numbers_of(detail.removesuffix(_WATCHING))


def reader_holds_a_row(detail: str) -> bool:
    return not detail.endswith(_WATCHING)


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
