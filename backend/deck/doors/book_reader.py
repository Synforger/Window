"""Reading a book into the rows the doors answer: every row with its labels, its marks, its why (`rules/why_of.py`), its place in the one order and what a project, a milestone and a theme come to (`doors/progress_view.py`), what it estimated, used and has left by account (`doors/account_tables.py`), the themes and the milestones it sits under (`doors/place_view.py`), what it asks of the operator (`turn_kind`, `rules/operator_do.py`), the
path from the goal to a row, and a row's whole picture (its lines, totals and marks). The doors take their rows from `kept_rows`,
which composes them once while the book stays as it is (`doors/kept_picture.py`). Reads only. Used by `routes/deck.py`,
`routes/deck_operator.py`, `doors/decision_door.py` and the pictures of the screens.
"""
from __future__ import annotations

import pickle
from typing import Any, Collection

from backend.deck.doors.account_tables import account_uses
from backend.deck.doors.holder_accounts import HolderAccounts
from backend.deck.doors.kept_picture import kept_picture
from backend.deck.doors.place_view import place_fields
from backend.deck.doors.progress_view import progress_fields
from backend.deck.doors.reply_marks import unseen_replies
from backend.deck.doors.row_view import accounts_json, follow_json, link_json, row_json, totals_json, why_json
from backend.deck.item import Item
from backend.deck.refused import Refused
from backend.deck.rules.due_follows import EVENT_KIND, Follow, due_kind_of, parse_follow
from backend.deck.rules.operator_do import turn_kind
from backend.deck.rules.prerequisites import rows_held_by_lines
from backend.deck.service import read_service, row_origin_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import State


def read_rows(database: DeckDatabase, book: str, *, with_accounts: bool = True) -> list[dict[str, Any]]:
    """Every row of the book, by id. `with_accounts=False` leaves `account_use` empty, for a caller that puts it in itself (the table
    of accounts is not part of the book)."""
    marks = read_service.marks_of_all(database)
    behind_operator = read_service.operator_waits_of_all(database)
    labels = read_service.labels_by_item(database)
    ranks = {item.id: place for place, item in enumerate(read_service.ordered_items(database))}
    done_times = read_service.done_times_of_all(database)
    items = read_service.list_items(database)
    by_id = {item.id: item for item in items}
    state_times = read_service.state_times_of_all(database)
    derived = read_service.derived_of_all(database)
    situations = read_service.situations_of_all(database)
    theme_counts = read_service.theme_counts_of_all(database)
    milestone_progress = read_service.milestone_progress_of_all(database)
    links = read_service.list_links(database)
    event_titles = read_service.event_titles(database, [found.target for item in items if isinstance(found := parse_follow(item.due_follows), Follow) and found.kind == EVENT_KIND])
    used = account_uses(database, items) if with_accounts else {}
    behind_lines = rows_held_by_lines(links, by_id)
    waited_by_id = {item.id: item for item in read_service.list_for_waits(database)}
    origins = row_origin_service.origins(database, items)
    holders = HolderAccounts.read()
    unseen = unseen_replies(database)
    return [{**row_json(book, item, labels.get(item.id or 0, ()), marks.get(item.id or 0, ()), ranks.get(item.id),
                        done_times.get(item.id or 0) if item.state is State.DONE else None, today=database.today(),
                        waits_on_line=item.id in behind_lines, holder_accounts=holders),
             "why": why_json(item, by_id, company_book=database.is_company), "state_at": state_times.get(item.id or 0),
             "due_kind": due_kind_of(item), "due_follow": follow_json(item, by_id, event_titles), "operator_waits": behind_operator.get(item.id or 0, []),
             "account_use": used.get(item.id or 0), "turn_kind": turn_kind(item, links, waited_by_id), **origins[item.id or 0],
             **progress_fields(item.id or 0, derived, situations, theme_counts, milestone_progress), **place_fields(item, by_id, links),
             "unseen_reply": item.id in unseen}
            for item in items]


def kept_rows(database: DeckDatabase, book: str, item_ids: Collection[int] | None = None) -> list[dict[str, Any]]:
    """The rows `read_rows` gives, by id: every row, or those of `item_ids` that the book has. What the book and the time say of
    them is composed once while neither has moved; what is not the book's to say (the accounts of the tier that holds a row, the
    amounts by account) is put in each time. The rows are the caller's own: what it writes into them stays with it."""
    kept = kept_picture(book, database, f"rows:{database.is_company}", lambda: read_rows(database, book, with_accounts=False))
    items = read_service.list_items(database)
    wanted = None
    if item_ids is not None:
        asked = set(item_ids)
        kept = [row for row in kept if row["id"] in asked]
        wanted = [item for item in items if item.id in asked]
    used = account_uses(database, items, wanted)
    holders = HolderAccounts.read()
    # a copy of every value through pickle: the same as `copy.deepcopy` for rows of plain values, many times faster
    rows: list[dict[str, Any]] = pickle.loads(pickle.dumps(kept, pickle.HIGHEST_PROTOCOL))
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
