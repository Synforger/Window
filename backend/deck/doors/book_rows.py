"""The rows of a book as the doors answer them: every row with its labels, its marks, its why (`rules/why_of.py`), its place in the one order and what a project, a milestone and a theme come to (`doors/progress_view.py`), what it estimated, used and has left by account (`doors/account_tables.py`), the themes and the milestones it sits under (`doors/place_view.py`) and what it asks of the operator (`turn_kind`, `rules/operator_do.py`).
What takes the whole book to say is read when the rows are made; each row is put together the first time it is asked for and kept, so that a
caller of one row does not wait for all the others. Reads only. Used by `doors/book_reader.py`.
"""
from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Any

from backend.deck.doors.account_tables import account_uses
from backend.deck.doors.holder_accounts import HolderAccounts
from backend.deck.doors.place_view import place_fields
from backend.deck.doors.progress_view import progress_fields
from backend.deck.doors.reply_marks import unseen_replies
from backend.deck.doors.row_view import follow_json, row_json, why_json
from backend.deck.item import Item
from backend.deck.rules.due_follows import EVENT_KIND, Follow, due_kind_of, parse_follow
from backend.deck.rules.operator_do import turn_kind
from backend.deck.rules.prerequisites import rows_held_by_lines
from backend.deck.service import read_service, row_origin_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import State


class BookRows(Sequence[dict[str, Any]]):
    """Every row of the book `book`, by id, as the book was when this was made. `with_accounts=False` leaves `account_use` empty, for
    a caller that puts it in itself (the table of accounts is not part of the book). The rows are shared by those who ask: a caller
    reads them and changes a copy."""

    def __init__(self, database: DeckDatabase, book: str, *, with_accounts: bool = True) -> None:
        self._book = book
        self._company_book = database.is_company
        self._today = database.today()
        self._marks = read_service.marks_of_all(database)
        self._behind_operator = read_service.operator_waits_of_all(database)
        self._labels = read_service.labels_by_item(database)
        self._ranks = {item.id: place for place, item in enumerate(read_service.ordered_items(database))}
        self._done_times = read_service.done_times_of_all(database)
        self._items = read_service.list_items(database)
        self._by_id = {item.id: item for item in self._items}
        self._state_times = read_service.state_times_of_all(database)
        self._derived = read_service.derived_of_all(database)
        self._situations = read_service.situations_of_all(database)
        self._theme_counts = read_service.theme_counts_of_all(database)
        self._milestone_progress = read_service.milestone_progress_of_all(database)
        self._links = read_service.list_links(database)
        self._event_titles = read_service.event_titles(database, [found.target for item in self._items
                                                                  if isinstance(found := parse_follow(item.due_follows), Follow) and found.kind == EVENT_KIND])
        self._used = account_uses(database, self._items) if with_accounts else {}
        self._behind_lines = rows_held_by_lines(self._links, self._by_id)
        self._waited_by_id = {item.id: item for item in read_service.list_for_waits(database)}
        self._origins = row_origin_service.origins(database, self._items)
        self._holders = HolderAccounts.read()
        self._unseen = unseen_replies(database)
        self._made: dict[int, dict[str, Any]] = {}

    def __len__(self) -> int:
        return len(self._items)

    def __getitem__(self, index: int | slice) -> Any:
        if isinstance(index, slice):
            return [self._row(item) for item in self._items[index]]
        return self._row(self._items[index])

    def of(self, item_ids: Collection[int]) -> list[dict[str, Any]]:
        """The rows of `item_ids` that the book has, by id."""
        return [self._row(self._by_id[item_id]) for item_id in sorted(set(item_ids) & self._by_id.keys())]

    def _row(self, item: Item) -> dict[str, Any]:
        number = item.id or 0
        made = self._made.get(number)
        if made is None:
            made = self._made.setdefault(number, self._put_together(item))
        return made

    def _put_together(self, item: Item) -> dict[str, Any]:
        number = item.id or 0
        return {**row_json(self._book, item, self._labels.get(number, ()), self._marks.get(number, ()), self._ranks.get(item.id),
                           self._done_times.get(number) if item.state is State.DONE else None, today=self._today,
                           waits_on_line=item.id in self._behind_lines, holder_accounts=self._holders),
                "why": why_json(item, self._by_id, company_book=self._company_book), "state_at": self._state_times.get(number),
                "due_kind": due_kind_of(item), "due_follow": follow_json(item, self._by_id, self._event_titles),
                "operator_waits": self._behind_operator.get(number, []), "account_use": self._used.get(number),
                "turn_kind": turn_kind(item, self._links, self._waited_by_id), **self._origins[number],
                **progress_fields(number, self._derived, self._situations, self._theme_counts, self._milestone_progress),
                **place_fields(item, self._by_id, self._links), "unseen_reply": item.id in self._unseen}
