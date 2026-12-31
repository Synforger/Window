"""Whether the wait of a row has ended: every row it needs is closed, what it says it waits for is one of those rows, and it was not put to wait again after
that row closed. Also whether the operator answered one of the needed rows after the line to it was drawn, which is what sends the row into the run. The one
place both are judged, for the write that closes a row and for the patrol. Pure. Used by `service/wait_release_service.py`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping, Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.rules.dates import parse_time
from backend.deck.rules.prerequisites import holds_back
from backend.deck.rules.wait_lines import names_other_book, rows_named, tabs_named, tiers_named
from backend.deck.vocabulary import CLOSED_STATES, EventKind, Level, LinkKind, State, WriterKind
from backend.deck.writer import CHECK_WRITER_ID

# The fields whose writing says anew what a row waits for. A day to look again and a reason shown to the operator leave the wait as it was.
_WAIT_TEXT_FIELDS = ("waiting_on", "wait_condition")
# What may not follow a tier id written in a sentence, or it is the id of another tier.
_GOES_ON = re.compile(r"[A-Za-z0-9_\-/]")


@dataclass(frozen=True, slots=True)
class Answer:
    """The operator's answer on the row `item_id`: their words, and when it was written."""

    item_id: int
    words: str
    at: str


def needed_lines(item: Item, links: Sequence[Link]) -> list[Link]:
    return [link for link in links if link.kind is LinkKind.DEPENDS and link.item_id == item.id]


def may_have_ended(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item]) -> bool:
    """Whether `item` is a waiting task with a `depends` line and none of them unmet, as far as the rows alone say (no record is read)."""
    return (item.state is State.WAITING and item.level is Level.TASK and bool(needed_lines(item, links))
            and not holds_back(item, links, items_by_id))


def ended_by(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item], records: Mapping[int, Sequence[Event]], book: str) -> list[int]:
    """The numbers of the rows whose closing ended the wait of `item`, empty while it still waits. `records` holds the record of the row and of every row it
    needs. A wait on a tier, on a number or in the words of the condition alone must point at a needed row; anything else it names that can be told apart
    (another row, another tier, a tab, a row of another book) keeps it."""
    if not may_have_ended(item, links, items_by_id):
        return []
    needed = [link.other_id for link in needed_lines(item, links) if link.other_id is not None]
    found = _pointed_at(item, needed, items_by_id, book)
    if not found or _written_again(records.get(item.id or 0, ()), [records.get(number, ()) for number in found]):
        return []
    return found


def answer_of(item: Item, links: Sequence[Link], records: Mapping[int, Sequence[Event]]) -> Answer | None:
    """The newest answer of the operator's among the rows `item` needs: on each, the last line that wrote an answer, when the operator wrote it or a tab did on
    their words, it did not take the answer away, and it is newer than the line to that row."""
    found: list[tuple[int, Answer]] = []
    for link in needed_lines(item, links):
        line = next((event for event in reversed(records.get(link.other_id or 0, ())) if event.kind is EventKind.ANSWERED), None)
        if line is None:
            continue
        written = (line.payload.get("answer") or {}).get("to")
        said = line.payload.get("operator_said")
        drawn, answered = parse_time(link.created_at), parse_time(line.at)
        if written and (said or line.writer_kind is WriterKind.HUMAN) and drawn is not None and answered is not None and answered > drawn:
            found.append((line.id, Answer(line.item_id, str(said or written), line.at)))
    return max(found, key=lambda one: one[0])[1] if found else None


def _pointed_at(item: Item, needed: Sequence[int], items_by_id: Mapping[int, Item], book: str) -> list[int]:
    """The rows of `needed` that what the row says it waits for points at; all of them when it says nothing."""
    waiting_on, condition = (item.waiting_on or "").strip(), (item.wait_condition or "").strip()
    if not waiting_on:
        if not condition:
            return list(needed)
        return [number for number in needed if number in rows_named(condition, book)]
    numbers = rows_named(waiting_on, book)
    if tabs_named(waiting_on) or names_other_book(waiting_on, book):
        return []
    if any((row := items_by_id.get(number)) is None or row.state not in CLOSED_STATES for number in numbers):
        return []
    tiers = tiers_named(waiting_on)
    holders = {number: items_by_id[number].assignee for number in needed}
    if any(not any(_is_the_tier(word, holder) for holder in holders.values()) for word in tiers):
        return []
    return [number for number in needed if number in numbers or any(_is_the_tier(word, holders[number]) for word in tiers)]


def _is_the_tier(word: str, holder: str | None) -> bool:
    """Whether the tier id `word` found in a sentence is `holder`: written with or without its agent, with a machine in front, or run into the words after it."""
    agent, _, tier = (holder or "").partition(":")
    if not tier:
        return False
    before, found, after = word.partition(tier)
    names_agent = before == "" or before == f"{agent}:" or before.endswith(f":{agent}:")
    return bool(found) and names_agent and not _GOES_ON.match(after)


def _written_again(record: Sequence[Event], needed_records: Sequence[Sequence[Event]]) -> bool:
    """Whether the row was put into its wait, or told anew what it waits for, after the rows that wait points at were closed."""
    closed = [line.id for one in needed_records if (line := _closing_line(one)) is not None]
    return bool(closed) and any(line.id > max(closed) and _says_the_wait(line) for line in record)


def _closing_line(record: Sequence[Event]) -> Event | None:
    """The last line that closed the row; the line that made it for a row that came in closed."""
    states = {state.value for state in CLOSED_STATES}
    closing = next((line for line in reversed(record) if line.kind is EventKind.STATE_CHANGED and line.payload.get("to") in states), None)
    return closing or next((line for line in record if line.kind is EventKind.CREATED), None)


def _says_the_wait(line: Event) -> bool:
    if line.writer_id == CHECK_WRITER_ID:
        return False
    if line.kind is EventKind.CREATED:
        return True
    if line.kind is EventKind.STATE_CHANGED:
        return line.payload.get("to") == State.WAITING.value and line.payload.get("from") != State.WAITING.value
    return line.kind is EventKind.FIELDS_CHANGED and any(name in line.payload for name in _WAIT_TEXT_FIELDS)
