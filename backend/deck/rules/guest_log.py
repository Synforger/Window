"""The work a tab of another tier writes on a row it does not hold (a guest): what a guest may not write, who made a row (whom its entry is told when no
tier holds the row), and how the entry is marked in the record so that nothing takes it for the holder working on the row. Who holds a row is
`doors/work_door.py`'s. Pure. Used by `doors/work_door.py`, `doors/row_view.py`, `service/item_service.py`, `rules/run_state.py`, `rules/held_rows.py`
and `rules/last_writer.py`.
"""
from __future__ import annotations

from typing import Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.vocabulary import CLOSED_STATES, EventKind, WriterKind

#: The key a `logged` line of the record carries when its writer does not hold the row; the line also names the writer's tier (`by_tier`).
GUEST_KEY = "guest"


def is_guest_line(line: Event) -> bool:
    return line.payload.get(GUEST_KEY) is True


def made_by(record: Sequence[Event]) -> tuple[str, str | None] | None:
    """`(tab id, tier id)` of the tab that made the row, from its record; None when no tab did."""
    line = next((event for event in record if event.kind is EventKind.CREATED), None)
    if line is None or line.writer_kind is not WriterKind.TAB:
        return None
    return line.writer_id, line.payload.get("by_tier")


def refusals(item: Item, *, decided: str | None, next_step: str | None, name: str | None, answer_to: str | None) -> list[str]:
    """The codes a guest's entry is refused with, none when it may be written. `answer_to` is the tier or the tab a value for a closed row is returned to."""
    if item.state in CLOSED_STATES:
        return [f"closed_to_guests:{answer_to or ''}"]
    asked = (("decided_by_holder", bool(decided and decided.strip())), ("next_by_holder", bool(next_step and next_step.strip())),
             ("not_your_row", name is not None))
    return [code for code, is_asked in asked if is_asked]
