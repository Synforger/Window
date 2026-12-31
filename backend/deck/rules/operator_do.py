"""What the operator does with their own hands (a "do"): a task assigned to them (`Item.is_operators_task`). Nothing is asked of it, so it is not
answered: it is on the operator's turn while it is open, is no proposal and not put away for someday, everything it needs first is closed and no
question put on it waits for an answer, and it leaves when they press "did it", Deck's own look at the machine (`done_check`) holds, or the tab that
made it closes it on the operator's words. A decision to put to them is asked on a task (`tabs deck ask`, `rules/question_rules.py`). Whether a row asks the
operator or waits for their hand is told here alone (`turn_kind`): the screen reads it and judges nothing of its own. Pure over the
rows. Used by `service/question_service.py`, `service/item_insert.py`, `rules/edit_rules.py`, `doors/your_turn.py` and `doors/book_reader.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.rules.readable_words import unreadable_problems
from backend.deck.rules.prerequisites import holds_back
from backend.deck.rules.question_rules import holds_asked_question, is_open_question, waits_for_a_do
from backend.deck.rules.required_fields import is_blank
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, Level, State

# What a row asks of the operator: answer it or do it.
QUESTION = "question"
DO = "do"
# What a task a tab makes for the operator says of itself, in the fields a question says it in, so that they read it without going to a conversation.
DO_STORY_FIELDS = ("since_last", "now_state")


@dataclass(frozen=True, slots=True)
class DoSpec:
    """The do an answer makes beside its task (`tabs deck answer --operator-does`): what the operator does, the day by, what makes it done, and the
    machine's own way to see it is done (`done_check`), if there is one."""

    title: str
    due: str | None
    done_condition: str | None
    check: str | None = None
    since_last: str | None = None
    now_state: str | None = None


def holds_question_words(item: Item) -> bool:
    """Whether a row holds a recommendation or candidates: the words of a question."""
    return not (is_blank(item.recommendation) and is_blank(item.candidates))


def is_open_do(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item]) -> bool:
    """Whether `item` is a do that waits for the operator's hand now. `links` are every line of the book and `items_by_id` the rows a wait is
    judged over (the closed ones out of sight among them)."""
    if not item.is_operators_task or item.state in CLOSED_STATES or item.state in (State.PROVISIONAL, State.SOMEDAY):
        return False
    return not holds_asked_question(item) and not holds_back(item, links, items_by_id)


def turn_kind(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item]) -> str | None:
    """What the row asks of the operator now: `DO` for a task of theirs whose turn it is, `QUESTION` for a row that asks, None for neither (a provisional
    row waits to be confirmed, not for this, and a row that only names them asks nothing). `links` and `items_by_id` as `is_open_do` takes them."""
    if item.state is State.PROVISIONAL:
        return None
    if is_open_do(item, links, items_by_id):
        return DO
    return QUESTION if is_open_question(item) and not waits_for_a_do(item, links, items_by_id) else None


def made_do_problems(item: Item) -> list[str]:
    """`operator_task_takes_no_question` for a task made for the operator that carries a recommendation or candidates: what the operator does is made
    without them, and a decision to put to them is asked with `tabs deck ask`."""
    return ["operator_task_takes_no_question"] if item.is_operators_task and holds_question_words(item) else []


def do_story_problems(item: Item) -> list[str]:
    """The codes of what a task for the operator that a tab writes lacks of what they read it with: what happened since they last touched the matter and how
    it stands now (`missing_field:since_last`, `missing_field:now_state`, `unreadable_words:<field>:<words>`, as a question is refused). Nothing for any
    other row. The operator's own writes are not asked (the caller's to see)."""
    if not item.is_operators_task:
        return []
    values = {name: getattr(item, name) for name in DO_STORY_FIELDS}
    return [f"missing_field:{name}" for name, value in values.items() if is_blank(value)] + unreadable_problems(values)


def do_row(asked: Item, spec: DoSpec, counterpart_tab: str) -> Item:
    """The do `spec` describes, as a new task beside the task `asked`: assigned to the operator, to do, with the tab that made it as its counterpart. What
    happened and how it stands are those of `spec`, else those the question of `asked` was asked with."""
    return Item(level=Level.TASK, parent_id=asked.parent_id, title=spec.title.strip(), assignee=OPERATOR, state=State.TODO, due=spec.due,
                done_condition=spec.done_condition, done_check=spec.check, counterpart_tab=counterpart_tab,
                since_last=spec.since_last or asked.since_last, now_state=spec.now_state or asked.now_state)
