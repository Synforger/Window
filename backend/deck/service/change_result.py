"""What a write gives back: the row as it is now, whether this write made it, and the tabs to tell (the mouth that took the write sends the words).
Returned by `service/item_service.py`.
"""
from __future__ import annotations

from dataclasses import dataclass

from backend.deck.item import Item
from backend.deck.notice import Notice


@dataclass(frozen=True, slots=True)
class ChangeResult:
    item: Item
    notices: tuple[Notice, ...] = ()
    created: bool = False
    # The open rows that were made for a row this write cancelled: they are said, not touched.
    asked_open: tuple[Item, ...] = ()
    # Whether this write took the row out of the run (a tab held it on the operator's words).
    left_run: bool = False
