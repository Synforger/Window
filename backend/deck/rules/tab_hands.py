"""What each tab has in hand, and how long: a tab holds a row from its `started` line until the row moves to done,
cancelled, waiting, someday or todo, or another tab takes the row up. A row that waited goes back into the hand of the tab
that last took it up when it moves to doing again (a move to todo alone does not). A tab with nothing in hand holds the row it
last let go of to wait, until that row moves to done, cancelled, someday or todo, or the tab takes another row up (another tab
taking the row up does not end it). The work of a tab at a moment is shared equally among the rows it holds then
(`rules/actual_span.py` cuts the stretches by it). Read from the lines of the record alone, so a later line never changes how
an earlier moment was shared.

Pure. Used by `doors/actual_fill.py` and `rules/actual_span.py`.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, NamedTuple, Sequence

from backend.deck.event import Event
from backend.deck.rules.dates import parse_time
from backend.deck.vocabulary import EventKind, State

_LET_GO = frozenset({State.DONE.value, State.CANCELLED.value, State.WAITING.value, State.SOMEDAY.value, State.TODO.value})
#: A row that waited and then moves here does not go back to the tab that had it
_OVER = frozenset({State.DONE.value, State.CANCELLED.value, State.SOMEDAY.value})
#: A row that moves here is no longer what a tab with an empty hand waits with
_NOT_WAITED_FOR = _OVER | {State.TODO.value}


class InHand(NamedTuple):
    """The row `item_id` is in the hand of `tab` from `start` to `end`; `end` is None while it still is."""

    item_id: int
    tab: str
    start: datetime
    end: datetime | None


def in_hand(events: Sequence[Event], name_of: Callable[[str], str] = str) -> list[InHand]:
    """Every holding the lines of `events` tell, in the order they began. `name_of` gives the one name of a tab that lines
    write in more than one way. A line with no time that can be read is left out."""
    timed = [(at, event) for event in events if (at := parse_time(event.at)) is not None]
    hands = _Hands()
    for at, event in sorted(timed, key=lambda pair: (pair[0], pair[1].id)):
        if event.kind is EventKind.STARTED:
            hands.take_up(event.item_id, name_of(event.writer_id), at)
        elif event.kind is EventKind.STATE_CHANGED:
            hands.move(event.item_id, event.payload.get("to"), at)
    every = [*hands.ended, *hands.held.values(), *hands.waiting_with.values()]
    return sorted((held for held in every if held.end is None or held.end > held.start), key=lambda held: (held.start, held.item_id))


class _Hands:
    """What the tabs hold as the lines are read in order."""

    def __init__(self) -> None:
        self.held: dict[int, InHand] = {}  # by row: taken up, and not let go of
        self.waiting_with: dict[str, InHand] = {}  # by tab: what a tab with nothing taken up holds
        self.ended: list[InHand] = []
        self._back_to: dict[int, str] = {}  # the tab a row that was let go of to wait goes back to
        self._last_waited: dict[str, int] = {}  # by tab: the row it last let go of to wait, while that still counts

    def take_up(self, item_id: int, tab: str, at: datetime) -> None:
        if self._last_waited.get(tab) != item_id:
            self._last_waited.pop(tab, None)
        held = self.held.get(item_id)
        if held is None or held.tab != tab:
            if held is not None:
                self.ended.append(held._replace(end=at))
            self._back_to.pop(item_id, None)
            self.held[item_id] = InHand(item_id, tab, at, None)
        self._settle([tab, *([held.tab] if held is not None else [])], at)

    def move(self, item_id: int, to: object, at: datetime) -> None:
        touched = []
        if to in _NOT_WAITED_FOR:
            touched = [tab for tab, waited in self._last_waited.items() if waited == item_id]
            for tab in touched:
                del self._last_waited[tab]
        held = self.held.get(item_id)
        if to in _LET_GO and held is not None:
            self.ended.append(self.held.pop(item_id)._replace(end=at))
            touched.append(held.tab)
            if to == State.WAITING.value:
                self._back_to[item_id] = held.tab
                self._last_waited[held.tab] = item_id
        elif to in _OVER:
            self._back_to.pop(item_id, None)
        elif to == State.DOING.value and item_id in self._back_to:
            tab = self._back_to.pop(item_id)
            self.held[item_id] = InHand(item_id, tab, at, None)
            touched.append(tab)
        self._settle(touched, at)

    def _settle(self, tabs: Sequence[str], at: datetime) -> None:
        """Begin or end what each of `tabs` holds for having nothing taken up."""
        for tab in tabs:
            waited = None if any(held.tab == tab for held in self.held.values()) else self._last_waited.get(tab)
            now = self.waiting_with.get(tab)
            if now is not None and now.item_id != waited:
                self.ended.append(self.waiting_with.pop(tab)._replace(end=at))
            if waited is not None and tab not in self.waiting_with:
                self.waiting_with[tab] = InHand(waited, tab, at, None)


def done_moments(events: Sequence[Event]) -> dict[int, list[datetime]]:
    """When each row was moved to done, in the order of the times."""
    found: dict[int, list[datetime]] = {}
    for event in events:
        if event.kind is EventKind.STATE_CHANGED and event.payload.get("to") == State.DONE.value and (at := parse_time(event.at)) is not None:
            found.setdefault(event.item_id, []).append(at)
    return {item_id: sorted(moments) for item_id, moments in found.items()}
