"""One book as the list reads it: its name, whether it is the company's or a personal one (`kind`, by its declaration), its rows, when the other machine's table of accounts they rest on was received, the lines between them, the health Deck advises, the late tasks under a goal or a project
and the child tabs working on a task. Reads only. Used by `routes/deck_operator.py` (the list of the screen) and by
`peer_given.py` (the same picture, for the other machine's screen).
"""
from __future__ import annotations

from typing import Any

from backend._common.state import sessions_meta
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors import account_tables, book_reader
from backend.deck.doors.kept_picture import kept_picture
from backend.deck.doors.row_view import link_json
from backend.deck.service import read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.routes.overview import is_busy


def _is_working_child(session_id: str) -> bool:
    """Whether the conversation is a child tab (one a tab opened to hand work to) whose claude is working now."""
    tab = sessions_meta.get(session_id)
    return tab is not None and tab.child and is_busy(session_id)


def book_picture(book: BookDeclaration, database: DeckDatabase, *, shares_values: bool = False) -> dict[str, Any]:
    """The picture of the book. What the book alone says is kept while it does not change (`doors/kept_picture.py`; its rows are
    those of `book_reader.kept_rows`, the same ones a read of one row takes); the amounts by account and the child tabs working are
    put in each time. `shares_values` is that of `kept_rows`: for a caller that only reads what the fields of a row hold."""
    kept = kept_picture(book.name, database, f"list:{database.is_company}", lambda: _of_the_book(book, database))
    return {**kept, "name": book.name, "kind": book.kind,
            "items": book_reader.kept_rows(database, book.name, shares_values=shares_values),
            "accounts_read_at": account_tables.accounts_read_at(database),
            "working_children": {str(item_id): count for item_id, count
                                 in read_service.working_children_of_tasks(database, _is_working_child, {tab_id: tab.deck_rows for tab_id, tab in list(sessions_meta.items())}).items()}}


def _of_the_book(book: BookDeclaration, database: DeckDatabase) -> dict[str, Any]:
    """The picture without what is put in each time (those keys hold their places, empty)."""
    return {"name": book.name, "kind": book.kind, "items": [],
            "accounts_read_at": None,
            "links": [link_json(link) for link in read_service.list_links(database)],
            "health_advice": {str(item_id): health.value for item_id, health in read_service.health_advice(database).items()},
            "obstacles": {str(item_id): titles for item_id, titles in read_service.late_task_titles(database).items()},
            "working_children": {}}
