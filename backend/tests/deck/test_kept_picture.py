"""What the screen's doors compose of a book is used again while the book stays as it is, and never once it may have changed: after a write (told to the screens or not), after
the day has turned, and for what is not the book's to say (which tabs are there and working) with no write at all."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import pytest

from backend._common.state import SessionDef
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors import book_picture as book_pictures
from backend.deck.doors import book_reader, deck_wake, your_turn
from backend.deck.doors.your_turn import read_your_turn
from backend.deck.proposal import ProposalWords
from backend.deck.service import item_service, proposal_service, question_service
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.tests.deck.builders import HUMAN, asked_form, build_tree, tab

ALPHA = tab("alpha", "tab-alpha")
ASK = dict(question="Which colour?", recommendation="A", candidates=["A", "B"], due="2026-12-20", **asked_form(["A", "B"]))
BOOK = BookDeclaration(name="personal", database_file=Path("unused.sqlite"), place=Path("."), boundary=None)


class _Clock:
    """A clock that stands where a test puts it."""

    def __init__(self) -> None:
        self.moment = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.moment


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def book(clock: _Clock, isolated_state: Any) -> Iterator[tuple[DeckDatabase, dict[str, int]]]:
    with DeckDatabase.open(MEMORY_PATH, clock=clock) as database:
        yield database, build_tree(database)


@pytest.fixture
def composed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """One entry for each time the rows of a book are composed for the list."""
    made: list[str] = []
    read_rows = book_reader.read_rows

    def counting(database: DeckDatabase, name: str, **options: Any) -> list[dict[str, Any]]:
        made.append(name)
        return read_rows(database, name, **options)

    monkeypatch.setattr(book_reader, "read_rows", counting)
    return made


def _turn(database: DeckDatabase) -> dict[str, Any]:
    return read_your_turn([("personal", database)])


def _row(database: DeckDatabase, item_id: int) -> dict[str, Any]:
    return next(row for row in book_pictures.book_picture(BOOK, database)["items"] if row["id"] == item_id)


def test_a_book_that_did_not_change_is_composed_once(book: tuple[DeckDatabase, dict[str, int]], composed: list[str]) -> None:
    database, _ = book
    first = book_pictures.book_picture(BOOK, database)
    assert book_pictures.book_picture(BOOK, database) == first and composed == ["personal"]


def test_a_write_is_shown_by_the_next_read(book: tuple[DeckDatabase, dict[str, int]]) -> None:
    database, ids = book
    question_service.ask_item(database, ALPHA, ids["task"], **ASK)
    assert [entry["item"]["id"] for entry in _turn(database)["open"]] == [ids["task"]]
    assert _row(database, ids["task"])["title"] == "task"
    item_service.update_item(database, HUMAN, ids["task"], {"title": "renamed"})
    assert _row(database, ids["task"])["title"] == "renamed"
    assert [entry["item"]["title"] for entry in _turn(database)["open"]] == ["renamed"]
    question_service.answer_question(database, HUMAN, ids["task"], "A")
    assert _turn(database)["open"] == []


def test_a_change_told_to_the_screens_composes_again(book: tuple[DeckDatabase, dict[str, int]], composed: list[str]) -> None:
    database, _ = book
    book_pictures.book_picture(BOOK, database)
    deck_wake.changed("personal")
    book_pictures.book_picture(BOOK, database)
    assert composed == ["personal", "personal"]


def test_a_book_that_became_a_companys_is_composed_again(book: tuple[DeckDatabase, dict[str, int]], composed: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    database, ids = book
    question_service.ask_item(database, ALPHA, ids["task"], **ASK)
    turns: list[str] = []
    of_book = your_turn._of_book
    monkeypatch.setattr(your_turn, "_of_book", lambda name, opened: (turns.append(name), of_book(name, opened))[1])
    for company in (False, True):
        database.use_company(company)
        _turn(database)
        book_pictures.book_picture(BOOK, database)
    assert turns == composed == ["personal", "personal"]


def test_the_turn_of_the_day_is_shown_with_no_write(book: tuple[DeckDatabase, dict[str, int]], clock: _Clock) -> None:
    database, ids = book
    question_service.ask_item(database, ALPHA, ids["task"], **ASK)
    question_service.answer_question(database, HUMAN, ids["task"], "A")
    assert [entry["item"]["id"] for entry in _turn(database)["answered"]] == [ids["task"]]
    project = str(ids["project"])
    assert project not in book_pictures.book_picture(BOOK, database)["obstacles"]
    clock.moment = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)
    assert _turn(database)["answered"] == []
    assert project in book_pictures.book_picture(BOOK, database)["obstacles"]


def test_what_only_the_tabs_change_is_shown_with_no_write(book: tuple[DeckDatabase, dict[str, int]], composed: list[str], isolated_state: Any,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    database, ids = book
    words = ProposalWords("why", "renames a task", "the operator asked", "It was asked on Monday.", "The task has no name yet.", "The task is renamed.")
    proposal_service.propose_change(database, ALPHA, ids["task"], {"title": "another name"}, proposal="names", words=words)
    item_service.move_state(database, ALPHA, ids["task"], "doing", session_id="child-tab")
    working = {"child-tab": False}
    monkeypatch.setattr(book_pictures, "_is_working_child", lambda session_id: working.get(session_id, False))
    assert [bundle["tab_alive"] for bundle in _turn(database)["proposals"]] == [False]
    assert book_pictures.book_picture(BOOK, database)["working_children"] == {}
    isolated_state.sessions_meta["tab-alpha"] = SessionDef(id="tab-alpha", agent_id="x", title="alpha", created_at=0)
    working["child-tab"] = True
    assert [bundle["tab_alive"] for bundle in _turn(database)["proposals"]] == [True]
    assert book_pictures.book_picture(BOOK, database)["working_children"] == {str(ids["task"]): 1}
    assert composed == ["personal"]
