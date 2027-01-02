"""Reading a book into what the doors answer: the rows (`doors/book_rows.py` says what a row carries), the path from the goal to a
row, and a row's whole picture (its lines, totals and marks). The doors take their rows from `kept_rows`, which composes them once
while the book stays as it is (`doors/kept_picture.py`). Reads only. Used by `routes/deck.py`, `routes/deck_operator.py`,
`doors/decision_door.py` and the pictures of the screens.
"""
from __future__ import annotations

import pickle
from typing import Any, Collection

from backend.deck.doors.account_tables import account_uses
from backend.deck.doors.book_rows import BookRows
from backend.deck.doors.holder_accounts import HolderAccounts
from backend.deck.doors.kept_picture import kept_picture
from backend.deck.doors.row_view import accounts_json, link_json, totals_json
from backend.deck.item import Item
from backend.deck.refused import Refused
from backend.deck.service import read_service
from backend.deck.store.deck_database import DeckDatabase


def read_rows(database: DeckDatabase, book: str, *, with_accounts: bool = True) -> BookRows:
    """Every row of the book, by id, each put together when it is first asked for (`doors/book_rows.py`). `with_accounts=False` leaves
    `account_use` empty, for a caller that puts it in itself (the table of accounts is not part of the book)."""
    return BookRows(database, book, with_accounts=with_accounts)


def kept_rows(database: DeckDatabase, book: str, item_ids: Collection[int] | None = None, *,
              shares_values: bool = False) -> list[dict[str, Any]]:
    """The rows `read_rows` gives, by id: every row, or those of `item_ids` that the book has. What the book and the time say of
    them is composed once while neither has moved, a row when it is first asked for; what is not the book's to say (the accounts
    of the tier that holds a row, the amounts by account) is put in each time. The rows are the caller's own: what it writes into
    them stays with it. With `shares_values` a row is still the caller's own, so it may put a field in or replace one, but what a
    field holds is the kept value itself, which the caller only reads: the list of the screen is several megabytes, and a copy
    of every value, with what it leaves for the garbage collector, costs more than reading it."""
    kept = kept_picture(book, database, f"rows:{database.is_company}", lambda: read_rows(database, book, with_accounts=False))
    items = read_service.list_items(database)
    wanted = None
    if item_ids is not None:
        asked = set(item_ids)
        composed = kept.of(asked)
        wanted = [item for item in items if item.id in asked]
    else:
        composed = list(kept)
    used = account_uses(database, items, wanted)
    holders = HolderAccounts.read()
    rows: list[dict[str, Any]]
    if shares_values:
        rows = [dict(row) for row in composed]
    else:
        # a copy of every value through pickle: the same as `copy.deepcopy` for rows of plain values, many times faster
        rows = pickle.loads(pickle.dumps(composed, pickle.HIGHEST_PROTOCOL))
    for row in rows:
        if "accounts" in row:
            row["accounts"] = accounts_json(row["assignee"], holders)
        row["account_use"] = used.get(row["id"])
    return rows


def path_of(item: Item, by_id: dict[int | None, Item]) -> list[dict[str, Any]]:
    """The rows above `item`, the goal first, each with its `permanent_key` (null unless it is a standing row) and its `assignee` and `owner`, from which the screen finds the tier a row stands in."""
    above: list[dict[str, Any]] = []
    current = by_id.get(item.parent_id) if item.parent_id is not None else None
    while current is not None:
        above.append({"id": current.id, "level": current.level.value, "title": current.title, "permanent_key": current.permanent_key,
                      "assignee": current.assignee, "owner": current.owner})
        current = by_id.get(current.parent_id) if current.parent_id is not None else None
    return list(reversed(above))


def read_one(database: DeckDatabase, book: str, item_id: int) -> dict[str, Any]:
    """The picture of one row: the row, the rows above it, its lines and its totals. Raises `Refused(["not_found"])`."""
    rows = kept_rows(database, book, [item_id])
    if not rows:
        raise Refused(["not_found"])
    by_id = {item.id: item for item in read_service.list_items(database)}
    return {"ok": True, "item": rows[0], "path": path_of(by_id[item_id], by_id),
            "links": [link_json(link) for link in read_service.links_of(database, item_id)],
            "totals": totals_json(read_service.totals_under(database, item_id))}
