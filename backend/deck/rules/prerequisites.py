"""What a row needs done first. A task says it in one of three ways: the rows its `depends` lines name, the declaration that nothing is needed
first (`no_depends`), or nothing yet. When a line stops holding its row back is judged here and only here, for the order of what to do, the notice of
a wait that ended and the refusal to take a row up or close it. Pure. Used by `rules/priority_order.py`, `rules/notices.py`, `rules/state_moves.py`,
`rules/marks.py`, `service/item_service.py` and `service/follow_service.py`.
"""
from __future__ import annotations

from typing import Mapping, Sequence

from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, Level, LinkKind, State


def is_met(other: Item | None) -> bool:
    """Whether the row a line names no longer holds the row that needs it: it is closed, done or cancelled. A line to another Deck file names no row
    that can be looked at (`None`), so it holds."""
    return other is not None and other.state in CLOSED_STATES


def holds_back(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item]) -> bool:
    """Whether a `depends` line of `item` is not met."""
    return any(link.kind is LinkKind.DEPENDS and link.item_id == item.id and not is_met(items_by_id.get(link.other_id)) for link in links)


def rows_held_by_lines(links: Sequence[Link], items_by_id: Mapping[int, Item]) -> set[int]:
    """The numbers of the rows that have a `depends` line that is not met (`holds_back` for every row at once)."""
    return {link.item_id for link in links if link.kind is LinkKind.DEPENDS and not is_met(items_by_id.get(link.other_id))}


def rows_with_lines(links: Sequence[Link]) -> set[int]:
    """The numbers of the rows that have a `depends` line, to a row or to another Deck file."""
    return {link.item_id for link in links if link.kind is LinkKind.DEPENDS}


def depends_unwritten(item: Item, has_line: bool) -> bool:
    """Whether `item` is an open task that has not said what it needs first: no line and no declaration. A task of the operator's, a proposal,
    a task put away for someday and a standing row are not asked."""
    return (item.level is Level.TASK and item.state not in CLOSED_STATES | {State.PROVISIONAL, State.SOMEDAY} and item.assignee != OPERATOR
            and item.permanent_key is None and not item.no_depends and not has_line)


def new_task_problems(item: Item, depends: Sequence[int]) -> list[str]:
    """What a task a tab makes lacks of what it needs first: `missing_field:depends` when it names no row and declares none."""
    if item.level is Level.TASK and not depends and not item.no_depends:
        return ["missing_field:depends"]
    return []
