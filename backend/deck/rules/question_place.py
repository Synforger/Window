"""Where a row the operator asked for may wait for the operator's answer: only on a row that holds its own question, so that the wait is on the operator's turn.
A tab's write is refused that leaves such a row behind the question of another row, puts it into a wait on the operator with no question, or gives a reason that
reads as such a wait. Not asked of a row that carries a label of rows asked together in one question, of a row that waits for a task of the operator's, or of a
write that carries the operator's words. Pure. Used by `service/hold_reason_service.py`.
"""
from __future__ import annotations

from datetime import date
from typing import Sequence

from backend.deck.item import Item
from backend.deck.rules.answer_wait_words import reads_as_waiting_for_operator
from backend.deck.rules.hold_reason import holds_back, writes_an_asked_for_row
from backend.deck.rules.prerequisites import is_met
from backend.deck.rules.question_rules import holds_asked_question, waits_on_operator
from backend.deck.rules.required_fields import is_blank
from backend.deck.vocabulary import CLOSED_STATES, State
from backend.deck.writer import Writer

NOT_ON_THIS_ROW = "question_not_on_this_row"


def _asks_now(row: Item | None) -> bool:
    return row is not None and row.state not in CLOSED_STATES and holds_asked_question(row)


def question_place_problems(before: Item | None, after: Item, *, writer: Writer, asked_by_operator: bool, given: str | None, today: date,
                            asked_together: bool, needed: Sequence[Item | None], drawn: Sequence[Item | None]) -> list[str]:
    """`question_not_on_this_row` when the write of `writer` that makes `after` out of `before` (`None` for a row that is made) would leave the row waiting for an
    answer of the operator's that is asked on no question of its own. `needed` are the rows the row depends on once the write is done (`None` for a line to
    another Deck file), `drawn` those of them whose line this write drew, `given` the reason the write carries, and `asked_together` says that the row carries a
    label of rows asked in one question."""
    if not writes_an_asked_for_row(after, writer=writer, asked_by_operator=asked_by_operator):
        return []
    if writer.answers_for_human or asked_together or holds_asked_question(after):
        return []
    if any(row is not None and row.is_operators_task and not is_met(row) for row in needed):
        return []  # it waits for the operator's hand
    behind = needed if holds_back(before, after, today) else drawn
    behind_a_question = after.state is not State.DOING and any(_asks_now(row) for row in behind)
    enters_wait = after.state is State.WAITING and (before is None or before.state is not State.WAITING)
    names_operator_now = after.state is not State.DOING and (before is None or not waits_on_operator(before))
    said = not is_blank(given) and reads_as_waiting_for_operator(given or "", waiting_on=after.waiting_on,
                                                                  needs_open_row=any(not is_met(row) for row in needed))
    return [NOT_ON_THIS_ROW] if behind_a_question or ((enters_wait or names_operator_now) and waits_on_operator(after)) or said else []
