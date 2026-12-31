"""The questions that wait for the operator come in the one order of what to do: a question held back by a dependency is last, one
whose deadline is within three days is first, then the hand order, then the due day. The order holds across books too: each row
carries an `order_key` (blocked, no deadline near, the place in its book, the due day, the book, the id) and the books are put
together by it, so a blocked row of one book is below an unblocked row of another, whatever their places in their own books."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

from backend.deck.doors.your_turn import read_your_turn
from backend.deck.sample.ticking_clock import TickingClock
from backend.deck.item import Item
from backend.deck.service import item_service, link_service, question_service
from backend.deck.sample import legacy_standing
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.deck.vocabulary import LinkKind, State
from backend.tests.deck.builders import ESTIMATES, HUMAN, asked_form, build_tree, estimated, operator_task, tab, task
from backend.tests.deck.deck_env import deck_env, make_tree  # noqa: F401

ALPHA = tab("alpha", "tab-alpha")
ALPHA_SAID = ALPHA.with_operator_said("put the deadline on it")


def ask(database: DeckDatabase, parent: int, title: str, due: str | None, **more) -> int:
    return item_service.create_item(database, ALPHA_SAID, operator_task(parent_id=parent, title=title, due=due, **more)).id


def asked(database: DeckDatabase, ids: dict, title: str) -> int:
    """A task with a question put on it."""
    row = item_service.create_item(database, ALPHA, task(parent_id=ids["project"], title=title, **ESTIMATES)).id
    question_service.ask_item(database, ALPHA, row, question="Which?", recommendation="yes", candidates=["yes", "no"], due="2026-12-05",
                              **asked_form(["yes", "no"]))
    return row


def answer(database: DeckDatabase, row: int, **more) -> None:
    question_service.answer_question(database, HUMAN, row, "yes", **more)


def another_task(database: DeckDatabase, ids: dict) -> int:
    return item_service.create_item(database, ALPHA, task(parent_id=ids["project"], title="other", **ESTIMATES)).id


def titles(*books: tuple[str, DeckDatabase]) -> list[str]:
    return [f"{entry['item']['book']}:{entry['item']['title']}" for entry in read_your_turn(list(books))["open"]]


def test_the_questions_come_blocked_last_near_deadline_first_then_by_the_hand_order_and_then_by_due(database: DeckDatabase) -> None:
    ids = build_tree(database)
    third = another_task(database, ids)
    blocked = asked(database, ids, "blocked")
    ask(database, ids["project"], "first in hand", "2026-12-20")
    ask(database, ids["project"], "second in hand", "2026-12-15")
    ask(database, ids["project"], "later task, nearer due", "2026-12-02")
    ask(database, ids["project"], "urgent", "2026-12-03", deadline="2026-12-03", deadline_with="the client")
    link_service.add_link(database, ALPHA, blocked, LinkKind.DEPENDS, third)
    assert titles(("personal", database)) == [
        "personal:urgent", "personal:first in hand", "personal:second in hand", "personal:later task, nearer due", "personal:blocked"]


def test_the_count_adds_the_bundles_and_the_answered_and_provisional_rows_are_not_changed_by_the_order(database: DeckDatabase) -> None:
    ids = build_tree(database)
    answered = asked(database, ids, "answered")
    ask(database, ids["project"], "waiting", "2026-12-06")
    answer(database, answered)
    maybe = item_service.create_item(database, ALPHA, estimated(task(parent_id=ids["project"], title="maybe", state=State.PROVISIONAL))).id
    turn = read_your_turn([("personal", database)])
    assert [entry["item"]["title"] for entry in turn["open"]] == ["waiting"] and turn["count"] == 2  # the open question and the bundle that holds the provisional row
    assert [entry["item"]["id"] for entry in turn["answered"]] == [answered]
    assert [[entry["item"]["id"] for entry in bundle["entries"]] for bundle in turn["proposals"]] == [[maybe]]


def test_an_answered_row_stays_for_seven_days_from_the_time_it_was_answered_and_goes_after(database: DeckDatabase) -> None:
    ids = build_tree(database)
    now = datetime.fromisoformat(database.now())
    fresh, edge, old = (asked(database, ids, title) for title in ("fresh", "edge", "old"))
    for row, days in ((fresh, 6.9), (edge, 7.2), (old, 30)):
        answer(database, row, at=(now - timedelta(days=days)).isoformat())
    turn = read_your_turn([("personal", database)])
    assert [entry["item"]["title"] for entry in turn["answered"]] == ["fresh"]


def test_the_answered_rows_are_counted_from_the_answer_not_from_a_later_edit(database: DeckDatabase) -> None:
    ids = build_tree(database)
    now = datetime.fromisoformat(database.now())
    row = asked(database, ids, "answered long ago")
    answer(database, row, at=(now - timedelta(days=9)).isoformat())
    item_service.update_item(database, HUMAN, row, {"next_step": "kept in mind"}, at=(now - timedelta(days=1)).isoformat())
    assert read_your_turn([("personal", database)])["answered"] == []


def two_books(first: Callable[[DeckDatabase, dict], None], second: Callable[[DeckDatabase, dict], None], extra_tasks: int = 0) -> tuple:
    """Two open books, "alpha" and "beta": `first` and `second` ask their questions in the tree each one is given. `beta` has
    `extra_tasks` more tasks before the one its question is under, so the place of its question in its own book is further down."""
    alpha, beta = DeckDatabase.open(MEMORY_PATH, clock=TickingClock()), DeckDatabase.open(MEMORY_PATH, clock=TickingClock())
    first(alpha, build_tree(alpha))
    beta_ids = build_tree(beta)
    for _ in range(extra_tasks):
        another_task(beta, beta_ids)
    second(beta, beta_ids)
    return alpha, beta


def test_a_blocked_row_of_one_book_is_below_an_unblocked_row_of_another_whatever_their_places_in_their_own_books() -> None:
    def blocked_in_alpha(database: DeckDatabase, ids: dict) -> None:
        link_service.add_link(database, ALPHA, asked(database, ids, "A blocked"), LinkKind.DEPENDS, another_task(database, ids))

    def free_in_beta(database: DeckDatabase, ids: dict) -> None:
        another_task(database, ids)
        ask(database, ids["project"], "B free", "2026-12-30")

    alpha, beta = two_books(blocked_in_alpha, free_in_beta, extra_tasks=3)
    try:
        turn = read_your_turn([("alpha", alpha), ("beta", beta)])
        assert [entry["item"]["title"] for entry in turn["open"]] == ["B free", "A blocked"]
        blocked, free = turn["open"][1], turn["open"][0]
        assert blocked["item"]["rank"] < free["item"]["rank"], "the place in its own book alone would put the blocked row first"
        assert [blocked["order_key"][0], free["order_key"][0]] == [1, 0]
    finally:
        alpha.close()
        beta.close()


def test_a_deadline_within_three_days_is_above_the_hand_order_of_another_book() -> None:
    def first_in_hand(database: DeckDatabase, ids: dict) -> None:
        ask(database, ids["project"], "A first in hand", "2026-12-05")

    def urgent_far_down(database: DeckDatabase, ids: dict) -> None:
        another_task(database, ids)
        ask(database, ids["project"], "B urgent", "2026-12-30", deadline="2026-12-03", deadline_with="the client")

    alpha, beta = two_books(first_in_hand, urgent_far_down, extra_tasks=3)
    try:
        turn = read_your_turn([("alpha", alpha), ("beta", beta)])
        assert [entry["item"]["title"] for entry in turn["open"]] == ["B urgent", "A first in hand"]
        assert [entry["order_key"][:2] for entry in turn["open"]] == [[0, 0], [0, 1]]
    finally:
        alpha.close()
        beta.close()


def test_in_one_book_the_rows_keep_the_order_of_their_places_and_the_key_names_them() -> None:
    database = DeckDatabase.open(MEMORY_PATH, clock=TickingClock())
    try:
        ids = build_tree(database)
        ask(database, ids["project"], "first in hand", "2026-12-20")
        later = ask(database, ids["project"], "second in hand", "2026-12-02")
        open_rows = read_your_turn([("personal", database)])["open"]
        assert [entry["item"]["title"] for entry in open_rows] == ["first in hand", "second in hand"]
        assert open_rows[1]["order_key"] == [0, 1, open_rows[1]["item"]["rank"], "2026-12-02", "personal", later]
        assert open_rows[0]["order_key"][2] < open_rows[1]["order_key"][2]
    finally:
        database.close()


def test_books_of_the_same_place_are_put_together_by_the_nearer_day_then_the_name_of_the_book() -> None:
    def book(due: str, **more) -> DeckDatabase:
        database = DeckDatabase.open(MEMORY_PATH, clock=TickingClock())
        ask(database, build_tree(database)["project"], "q", due, **more)
        return database

    opened = {"zeta": book("2026-12-10"), "alpha": book("2026-12-20"), "beta": book("2026-12-10"), "gamma": book("2026-12-30"),
              "urgent": book("2026-12-30", deadline="2026-12-03", deadline_with="the client")}
    try:
        assert titles(*opened.items()) == ["urgent:q", "beta:q", "zeta:q", "alpha:q", "gamma:q"]
    finally:
        for database in opened.values():
            database.close()


def test_a_task_of_the_operator_that_needs_something_first_is_not_on_their_turn(database: DeckDatabase) -> None:
    ids = build_tree(database)
    ask(database, ids["project"], "someday", None, state=State.SOMEDAY)
    held = ask(database, ids["project"], "held", "2026-12-25")
    link_service.add_link(database, ALPHA, held, LinkKind.DEPENDS, another_task(database, ids))
    ask(database, ids["project"], "free", "2026-12-25")
    assert titles(("personal", database)) == ["personal:free"]


def test_the_way_of_a_question_names_the_standing_rows_by_their_key_and_no_other_row(database: DeckDatabase) -> None:
    ids = build_tree(database)
    ask(database, ids["project"], "under real rows", "2026-12-20")
    decision = Item(title="Spend?", counterpart_tab="tab-alpha", needs_human=True, due="2026-12-15", recommendation="yes",
                    candidates=("yes", "no"), done_condition="decided")
    legacy_standing.add_decision_without_parent(database, ALPHA, tab_name="deck", tier_id="alpha", item=decision)
    ways = {entry["item"]["title"]: [step["permanent_key"] for step in entry["path"]] for entry in read_your_turn([("personal", database)])["open"]}
    assert ways["under real rows"] == [None, None]
    assert ways["Spend?"] == ["goal:daily", "project:daily:deck"]


def test_the_card_of_a_row_says_what_the_operator_said_about_that_row_and_not_about_the_row_above_it(deck_env) -> None:
    ids = make_tree(deck_env)
    said_above = deck_env.client.patch(f"/deck/items/personal/{ids['project']}", json={"tab": "ses_deck", "operator_said": True, "changes": {"description": "about the project"}})
    assert said_above.status_code == 200, said_above.text
    asked = deck_env.client.post(f"/deck/items/personal/{ids['task']}/ask", json={
        "tab": "ses_deck", "question": "Which one?", "recommendation": "a", "candidates": ["a", "b"], "due": "2099-12-01", **asked_form(["a", "b"])})
    assert asked.status_code == 200, asked.text
    [entry] = deck_env.screen.get("/deck/operator/your-turn").json()["open"]
    assert entry["item"]["id"] == ids["task"] and entry["last_touch"] is None
