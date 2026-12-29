"""What a row needs done first: the rows its `depends` lines name, and when such a line stops holding the row back. The one place that says it, for
the order of what to do, the notice of a wait that ended and the refusal to take a row up or close it. Pure. Used by `rules/priority_order.py`,
`rules/notices.py`, `rules/state_moves.py` and `service/item_service.py`.
"""
from __future__ import annotations

from typing import Mapping, Sequence

from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.vocabulary import CLOSED_STATES, LinkKind


def is_met(other: Item | None) -> bool:
    """Whether the row a line names no longer holds the row that needs it: it is closed, done or cancelled. A line to another Deck file names no row
    that can be looked at (`None`), so it holds."""
    return other is not None and other.state in CLOSED_STATES


def holds_back(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item]) -> bool:
    """Whether a `depends` line of `item` is not met."""
    return any(link.kind is LinkKind.DEPENDS and link.item_id == item.id and not is_met(items_by_id.get(link.other_id)) for link in links)
