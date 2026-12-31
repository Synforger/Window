"""Where a row may wait for the operator: only with something of its own for them, a question that has no answer yet or a task of theirs that it needs.
A tab's write is refused that puts any task on the operator with neither. For a row the operator asked for it is also refused when it leaves the row behind
the question of another row, or gives a reason that reads as such a wait. Not asked of a row that carries a label of rows asked together in one question, or
of a write that carries the operator's words. Pure. Used by `service/hold_reason_service.py` (the writes) and `service/follow_service.py` (the rows that
stand so now).
"""
from __future__ import annotations

from datetime import date
from typing import Sequence

from backend.deck.item import Item
from backend.deck.rules.answer_wait_words import reads_as_waiting_for_operator
from backend.deck.rules.hold_reason import holds_back, writes_an_asked_for_row
from backend.deck.rules.prerequisites import is_met
from backend.deck.rules.question_rules import holds_asked_question, waits_on_operator, waits_without_question
from backend.deck.rules.required_fields import is_blank
from backend.deck.vocabulary import CLOSED_STATES, Level, State
from backend.deck.writer import CLIENT_WRITER_ID, Writer

NOT_ON_THIS_ROW = "question_not_on_this_row"


def _asks_now(row: Item | None) -> bool:
    return row is not None and row.state not in CLOSED_STATES and holds_asked_question(row)


def _waits_for_a_hand(needed: Sequence[Item | None]) -> bool:
    return any(row is not None and row.is_operators_task and not is_met(row) for row in needed)


def _puts_on_operator(before: Item | None, after: Item) -> bool:
    """Whether the write is the one that makes the row stand on the operator with nothing to answer: it names them, takes the question away, or moves the
    row into waiting. A row that stood so before and is written for something else is left to the list of rows off the rules."""
    if before is None or not waits_on_operator(before) or holds_asked_question(before):
        return True
    return after.state is State.WAITING and before.state is not State.WAITING


def stands_with_nothing_asked(item: Item, *, needed: Sequence[Item | None], asked_together: bool) -> bool:
    """Whether the row stands on the operator now with no open question and no task of theirs that it needs."""
    return item.level is Level.TASK and waits_without_question(item) and not asked_together and not _waits_for_a_hand(needed)


def question_place_problems(before: Item | None, after: Item, *, writer: Writer, asked_by_operator: bool, given: str | None, today: date,
                            asked_together: bool, needed: Sequence[Item | None], drawn: Sequence[Item | None]) -> list[str]:
    """`question_not_on_this_row` when the write of `writer` that makes `after` out of `before` (`None` for a row that is made) would leave the row waiting for the
    operator with nothing of its own for them. `needed` are the rows the row depends on once the write is done (`None` for a line to another Deck file),
    `drawn` those of them whose line this write drew, `given` the reason the write carries, and `asked_together` says that the row carries a label of rows
    asked in one question."""
    if writer.answers_for_human or writer.is_check or writer.id == CLIENT_WRITER_ID:
        return []
    if stands_with_nothing_asked(after, needed=needed, asked_together=asked_together) and _puts_on_operator(before, after):
        return [NOT_ON_THIS_ROW]
    if not writes_an_asked_for_row(after, writer=writer, asked_by_operator=asked_by_operator):
        return []
    if asked_together or holds_asked_question(after) or _waits_for_a_hand(needed):
        return []
    behind = needed if holds_back(before, after, today) else drawn
    behind_a_question = after.state is not State.DOING and any(_asks_now(row) for row in behind)
    said = not is_blank(given) and reads_as_waiting_for_operator(given or "", waiting_on=after.waiting_on,
                                                                  needs_open_row=any(not is_met(row) for row in needed))
    return [NOT_ON_THIS_ROW] if behind_a_question or said else []
