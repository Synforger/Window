"""What the readers of the whole book ask of the record, kept in memory and carried on by the lines added since. The record is
only added to (`store/event_log.py`; the table refuses a change or a removal), so a line that was taken once never has to be
read again, however often the book is written. No file and no query here: `event_log.py` hands the lines over, oldest first,
and decides what may be kept.
"""
from __future__ import annotations

from typing import Collection

from backend.deck.event import Event
from backend.deck.rules.party_form import PartyForm
from backend.deck.vocabulary import EventKind, State, WriterKind


class KeptRecord:
    """The record of a book up to the line `last_id`, with the tier ids read in the form `parties`."""

    def __init__(self, parties: PartyForm) -> None:
        self.parties = parties
        self.last_id = 0
        self.last_times: dict[int, str] = {}
        self.state_times: dict[int, str] = {}
        self.done_times: dict[int, str] = {}
        self.due_changes: list[Event] = []
        self.review_lines: list[Event] = []
        # tuples, so that a copy of the record shares them
        self._origin_lines: dict[int, tuple[Event, ...]] = {}
        self._moves: dict[int, tuple[Event, ...]] = {}

    def copy(self) -> KeptRecord:
        """The same record, to take lines that may yet be rolled back."""
        copied = KeptRecord(self.parties)
        copied.last_id = self.last_id
        for name in ("last_times", "state_times", "done_times", "due_changes", "review_lines", "_origin_lines", "_moves"):
            setattr(copied, name, getattr(self, name).copy())
        return copied

    def take(self, event: Event) -> None:
        """Carry the record on by its next line."""
        payload = event.payload
        if event.kind is not EventKind.PATROLLED:
            _keep_later(self.last_times, event)
        if event.kind in (EventKind.CREATED, EventKind.STATE_CHANGED):
            _keep_later(self.state_times, event)
        if event.kind is EventKind.STATE_CHANGED:
            _add_line(self._moves, event)
            if payload.get("to") == State.DONE.value:
                _keep_later(self.done_times, event)
        if event.kind is EventKind.DATES_CHANGED and payload.get("due") is not None:
            self.due_changes.append(event)
        if event.kind is EventKind.REVIEWED or payload.get("review") is True:
            self.review_lines.append(event)
        if _says_origin(event):
            _add_line(self._origin_lines, event)
        self.last_id = event.id

    def origin_lines_of(self, item_ids: Collection[int]) -> list[Event]:
        """The lines of the rows `item_ids` that say who asked for a row or put it into the run, oldest first."""
        return _lines_of(self._origin_lines, item_ids)

    def moves_of(self, item_ids: Collection[int], to: State) -> list[Event]:
        """The lines that moved one of the rows `item_ids` into the state `to`, oldest first."""
        return [line for line in _lines_of(self._moves, item_ids) if line.payload.get("to") == to.value]


def _says_origin(event: Event) -> bool:
    """A line that made or gave a row by the operator or with their words, one that keeps the words Deck found for a request, and one that
    wrote a time into `run_at`."""
    payload = event.payload
    if event.kind in (EventKind.CREATED, EventKind.ASSIGNEE_CHANGED):
        return event.writer_kind is WriterKind.HUMAN or payload.get("operator_said") is not None
    if event.kind is EventKind.PATROLLED:
        return payload.get("request_words") is not None
    change = payload.get("run_at") if event.kind is EventKind.FIELDS_CHANGED else None
    return isinstance(change, dict) and change.get("to") is not None


def _keep_later(times: dict[int, str], event: Event) -> None:
    # a line may be stamped with an earlier time than the one before it (a row moved from another list)
    if event.at > times.get(event.item_id, ""):
        times[event.item_id] = event.at


def _add_line(lines: dict[int, tuple[Event, ...]], event: Event) -> None:
    lines[event.item_id] = (*lines.get(event.item_id, ()), event)


def _lines_of(lines: dict[int, tuple[Event, ...]], item_ids: Collection[int]) -> list[Event]:
    return sorted((line for item_id in set(item_ids) for line in lines.get(item_id, ())), key=lambda line: line.id)
