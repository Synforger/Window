"""Whether the wait of a row has ended: every row it needs is closed, what it says it waits for is one of those rows, it was not put to wait again after
that row closed, and the operator does not hold it in the wait (`stopped_on_words`). A row with no line waits by its words alone, which name a row only by a number with its book in front, or by `waiting_on` being one number.
Also which answer of the operator's and which row of the run the row follows, which is what sends it into the run. The one place these are judged, for the
write that closes a row and for the patrol. Pure. Used by `service/wait_release_service.py`, `service/run_service.py` and `service/item_service.py`.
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
from backend.deck.rules.wait_lines import names_other_book, rows_named, rows_named_with_book, sole_row, tabs_named, tiers_named
from backend.deck.vocabulary import CLOSED_STATES, EventKind, Level, LinkKind, State, WriterKind
from backend.deck.writer import CHECK_WRITER_ID

# The fields whose writing says anew what a row waits for. A day to look again and a reason shown to the operator leave the wait as it was.
WAIT_TEXT_FIELDS = ("waiting_on", "wait_condition")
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


def rows_in_words(item: Item, book: str) -> list[int]:
    """The rows the words of a wait name, for a row that has no line: by a number with the book in front, in whom it waits on or in its condition, or by
    whom it waits on being one number. A bare number in a sentence names none: it is as often the number of a pull request."""
    waiting_on = item.waiting_on or ""
    found = [*rows_named_with_book(waiting_on, book), *rows_named_with_book(item.wait_condition or "", book)]
    if (alone := sole_row(waiting_on)) is not None:
        found.append(alone)
    return [number for number in dict.fromkeys(found) if number != item.id]


def may_have_ended(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item], book: str) -> bool:
    """Whether `item` is a waiting task whose `depends` lines are all met, or one with no line whose words name a row, as far as the rows alone say (no
    record is read). A row with a time it starts at waits for that time, whatever closes."""
    if item.state is not State.WAITING or item.level is not Level.TASK or item.wait_until is not None:
        return False
    if needed_lines(item, links):
        return not holds_back(item, links, items_by_id)
    return bool(rows_in_words(item, book))


def ended_by(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item], records: Mapping[int, Sequence[Event]], book: str) -> list[int]:
    """The numbers of the rows whose closing ended the wait of `item`, empty while it still waits. `records` holds the record of the row and of every row
    it needs or names. A wait on a tier, on a number or in the words of the condition alone must point at a needed row; anything else it names that can be
    told apart (an open row, another tier, a tab, a row of another book) keeps it."""
    if not may_have_ended(item, links, items_by_id, book) or stopped_on_words(item, records.get(item.id or 0, ())):
        return []
    named = rows_in_words(item, book)
    if any(not _is_closed(items_by_id.get(number)) for number in named):
        return []
    needed = [link.other_id for link in needed_lines(item, links) if link.other_id is not None]
    found = _pointed_at(item, needed, items_by_id, book) if needed else _pointed_at_by_words(item, named, items_by_id, book)
    if not found or _written_again(records.get(item.id or 0, ()), [records.get(number, ()) for number in found]):
        return []
    return found


def stopped_on_words(item: Item, record: Sequence[Event]) -> bool:
    """Whether the operator holds the row in its wait, so that nothing but them takes it on: it waits, and the move that put it into the wait, or the last
    writing of what it waits for since, is their own or carries their words. A run they pressed, or one put in on their words, after that lifts it. The line
    that made a row is not looked at: its words ask for the work. A row with a time starts by itself then, so nothing holds it there."""
    if item.state is not State.WAITING or item.wait_until is not None:
        return False
    began = next((line for line in reversed(record) if _moves_to_waiting(line)), None)
    since = began.id if began is not None else 0
    text = next((line for line in reversed(record) if line.id >= since and line.writer_id != CHECK_WRITER_ID and _writes_wait_text(line)), None)
    stops = [line.id for line in (began, text) if line is not None and _on_operator_word(line)]
    return bool(stops) and not any(line.id > max(stops) and _puts_in_run(line) and _on_operator_word(line) for line in record)


def lines_drawn(item: Item, links: Sequence[Link], records: Mapping[int, Sequence[Event]], book: str) -> list[tuple[int, str]]:
    """The rows `item` waits for, each with when it was tied to it: the time of the line, or for a row with no line when its wait was last written."""
    if lines := needed_lines(item, links):
        return [(link.other_id, link.created_at) for link in lines if link.other_id is not None]
    written = next((line.at for line in reversed(records.get(item.id or 0, ())) if _says_the_wait(line)), "")
    return [(number, written) for number in rows_in_words(item, book)]


def answer_of(tied: Sequence[tuple[int, str]], records: Mapping[int, Sequence[Event]]) -> Answer | None:
    """The newest answer of the operator's among the rows of `tied` (`lines_drawn`): on each, the last line that wrote an answer, when the operator wrote
    it or a tab did on their words, it did not take the answer away, and it is newer than the tie to that row."""
    found: list[tuple[int, Answer]] = []
    for number, tied_at in tied:
        line = next((event for event in reversed(records.get(number, ())) if event.kind is EventKind.ANSWERED), None)
        if line is None:
            continue
        written = (line.payload.get("answer") or {}).get("to")
        said = line.payload.get("operator_said")
        drawn, answered = parse_time(tied_at), parse_time(line.at)
        if written and (said or line.writer_kind is WriterKind.HUMAN) and drawn is not None and answered is not None and answered > drawn:
            found.append((line.id, Answer(line.item_id, str(said or written), line.at)))
    return max(found, key=lambda one: one[0])[1] if found else None


def followed_row(item: Item, ended: Sequence[int], items_by_id: Mapping[int, Item]) -> int | None:
    """The row of `ended` that `item` follows in the run: one that is in the run and stands under the same parent; None when there is none."""
    return next((number for number in ended if (row := items_by_id.get(number)) is not None and row.run_at is not None
                 and row.parent_id is not None and row.parent_id == item.parent_id), None)


def _is_closed(row: Item | None) -> bool:
    return row is not None and row.state in CLOSED_STATES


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
    if any(not _is_closed(items_by_id.get(number)) for number in numbers):
        return []
    tiers = tiers_named(waiting_on)
    holders = {number: items_by_id[number].assignee for number in needed}
    if any(not any(_is_the_tier(word, holder) for holder in holders.values()) for word in tiers):
        return []
    return [number for number in needed if number in numbers or any(_is_the_tier(word, holders[number]) for word in tiers)]


def _pointed_at_by_words(item: Item, named: Sequence[int], items_by_id: Mapping[int, Item], book: str) -> list[int]:
    """`named` (`rows_in_words`, all closed) for a row with no line, unless whom it waits on is somebody else: it is empty, or names one of those rows or
    the tier that holds one, and no tier, tab or book besides."""
    waiting_on = (item.waiting_on or "").strip()
    if not waiting_on:
        return list(named)
    if tabs_named(waiting_on) or names_other_book(waiting_on, book):
        return []
    tiers = tiers_named(waiting_on)
    holders = [items_by_id[number].assignee for number in named]
    if any(not any(_is_the_tier(word, holder) for holder in holders) for word in tiers):
        return []
    names_a_row = bool(rows_named_with_book(waiting_on, book)) or sole_row(waiting_on) is not None
    return list(named) if names_a_row or tiers else []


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
    return _writes_wait_text(line)


def _moves_to_waiting(line: Event) -> bool:
    """Whether the line is a move into the wait. The return of a row that was put back is none: it is in the wait it had."""
    return line.kind is EventKind.STATE_CHANGED and line.payload.get("to") == State.WAITING.value and not line.payload.get("back_restored")


def _writes_wait_text(line: Event) -> bool:
    return line.kind is EventKind.FIELDS_CHANGED and any(name in line.payload for name in WAIT_TEXT_FIELDS)


def _puts_in_run(line: Event) -> bool:
    written = line.payload.get("run_at")
    return isinstance(written, dict) and bool(written.get("to"))


def _on_operator_word(line: Event) -> bool:
    return line.writer_kind is WriterKind.HUMAN or bool(line.payload.get("operator_said"))
