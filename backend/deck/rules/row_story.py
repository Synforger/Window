"""How a row stands now, in one line, taken from the row alone, so that the line of a row in your turn and the sheet of the row say the same. A row that
is closed says what was made or why it was dropped; an open one says, the first it holds of: how things stand as it was asked or given to the operator,
why it is held back, what it waits for, and the next step. The question a row asks is not such a line: the screens show it as what is asked. Pure. Used by
`doors/row_view.py`.
"""
from __future__ import annotations

from backend.deck.item import Item
from backend.deck.rules.question_rules import holds_asked_question, is_answered
from backend.deck.rules.required_fields import is_blank
from backend.deck.vocabulary import State


def _first_paragraph(text: str | None) -> str | None:
    return (text or "").strip().split("\n\n", 1)[0].strip() or None


def now_line(item: Item, *, hold_reason: str | None) -> dict[str, str] | None:
    """`{kind, text}` of how the row stands now (`kind` is the field the line is taken from), None when the row holds nothing to say it with.
    `hold_reason` is the reason the row is shown to be held back with now (None when it is not)."""
    if item.state is State.DONE:
        found = [("done_evidence", _first_paragraph(item.done_evidence))]
    elif item.state is State.CANCELLED:
        found = [("cancel_reason", _first_paragraph(item.cancel_reason))]
    else:
        found = [("now_state", None if is_answered(item) else item.now_state),
                 ("hold_reason", hold_reason),
                 ("wait_condition", None if holds_asked_question(item) else item.wait_condition),
                 ("next_step", item.next_step)]
    return next(({"kind": kind, "text": text.strip()} for kind, text in found if not is_blank(text)), None)
