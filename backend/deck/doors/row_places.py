"""Where a row can be talked about: the tiers that hold it and the other machines it may have a tab on. Used by `doors/word_route.py`,
`doors/talk_sending.py` and `doors/row_conversation.py`.
"""
from __future__ import annotations

from backend._common import config as _config
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors.tier_id import split_tier_id
from backend.deck.item import Item
from backend.deck.service import read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import Level


def peers_of(declaration: BookDeclaration) -> list[str]:
    """The other machines a row of the book may have a tab on: none for a book inside a boundary."""
    return sorted(_config.AGENT_MESSAGE_PEERS) if declaration.boundary is None else []


def tiers_holding(database: DeckDatabase, item: Item) -> list[str]:
    """The tiers that hold the row, the one that holds the task it is under first (the task itself, for a task that asks): the task's assignee, its owner,
    the row's owner."""
    task = item if item.level is Level.TASK else read_service.get_item(database, item.parent_id) if item.parent_id is not None else None
    named = [task.assignee, task.owner] if task is not None else []
    return [tier_id for tier_id in dict.fromkeys([*named, item.owner]) if tier_id and split_tier_id(tier_id) is not None]
