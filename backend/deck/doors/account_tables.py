"""The amounts of a book's rows said by account: reads the table of accounts by tier and the yardstick, the parts the rows
have used and the stamps of their estimates, and gives them to `rules/account_use.py`. Reads only. Used by
`doors/book_reader.py`, `doors/book_picture.py` and `doors/outlook.py`.
"""
from __future__ import annotations

from typing import Any, Sequence

from backend.deck.doors.yardstick import Yardstick
from backend.deck.item import Item
from backend.deck.rules.account_use import MachineTable, Reckoning, uses_of_rows
from backend.deck.rules.outlook_window import holder_of
from backend.deck.service import read_service
from backend.deck.store.deck_database import DeckDatabase


def read_reckoning(database: DeckDatabase) -> Reckoning:
    """What it takes to say the amounts of the rows of the book by account."""
    yardstick = Yardstick.read()
    own = MachineTable(yardstick.accounts_of, yardstick.weight_of)
    return Reckoning(lambda _item_id: own, read_service.spent_parts_of_all(database),
                     read_service.estimate_stamps_of_all(database))


def account_uses(database: DeckDatabase, items: Sequence[Item]) -> dict[int, dict[str, Any] | None]:
    """The `account_use` of each row of `items` that holds a value or has one under it, by row id."""
    by_id = {item.id: item for item in items}
    uses = uses_of_rows(items, lambda item: holder_of(item, by_id), read_reckoning(database))
    return {item_id: use.as_json() for item_id, use in uses.items()}


def accounts_read_at() -> str | None:
    """When the table of the other machine that these amounts rest on was last received; None where they rest on this
    machine's alone."""
    return None
