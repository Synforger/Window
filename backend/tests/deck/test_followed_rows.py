"""Closing a row starts the one that waited for it, in the closing write and with nobody typing anything: it goes into the run when it follows a row of the
run under the same parent (or the operator made or gave it on the screen or answered what it waited on), its tier is told once, and the close says which rows come next."""
from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from backend.deck.doors import check_door, notice_sender, open_books, peer_commit, run_door
from backend.deck.notice import Notice
from backend.deck.rules.done_check_rules import Verdict
from backend.deck.service import item_service, pending_notice_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.vocabulary import NoticeKind
from backend.tests.deck.builders import ACTUALS, ESTIMATES, HUMAN
from backend.tests.deck.deck_env import CLIENT_TIER_ID, DECK_TIER_ID, deck_env  # noqa: F401
from backend.tests.deck.run_look_env import (
    cut, move, pass_minutes, patrol, press, row_of, screen_row, settled, tab_line, tab_row, told, wait, world,  # noqa: F401
)

START = "実行中の行です。 始めてください"
PROOF = "x https://example.test/proof"


def finish(env, item: int, *, how: str = "done", tab: str = "ses_deck") -> dict:
    """The row is closed, done by the tab that holds it or cancelled on the screen. → what the close answered."""
    pass_minutes(env)
    if how == "done":
        answer = env.client.post(f"/deck/items/personal/{item}/state", json={"tab": tab, "to": "done", "evidence": PROOF})
    else:
        answer = env.screen.post(f"/deck/operator/items/personal/{item}/state", json={"to": "cancelled", "reason": "not needed"})
    assert answer.status_code == 200, answer.json()
    assert settled()
    return answer.json()


def started(env, item: int) -> bool:
    row = row_of(env, item)
    return row["state"] == "todo" and row["run"] is not None


def starts(env, item: int) -> list[str]:
    """The tabs that were told to start the row."""
    return [tab for tab, text in env.typed if START in text and f"#{item}" in text.replace(f'item="{item}"', f"#{item}")]


def front_in_run(env, title: str = "Front") -> int:
    item = screen_row(env, title)
    press(env, item)
    env.typed.clear()
    return item


@pytest.mark.parametrize("how", ["done", "cancelled"])
def test_closing_the_front_of_a_chain_starts_the_next_row_and_closing_that_one_the_last(world, how):
    front = front_in_run(world)
    middle = tab_row(world, "Middle", CLIENT_TIER_ID, needs=(front,))
    wait(world, middle, waiting_on=f"#{front}", depends=[front])
    last = tab_row(world, "Last", DECK_TIER_ID, needs=(middle,))

    finish(world, front, how=how)

    assert started(world, middle) and not started(world, last)
    assert starts(world, middle) == ["ses_client"]
    found = row_of(world, middle)["started_by"]
    assert (found["kind"], found["item_id"], found["title"]) == ("after_done" if how == "done" else "after_cancel", front, "Front")

    finish(world, middle, how=how, tab="ses_client")

    assert started(world, last) and starts(world, last) == ["ses_deck"]


def row_elsewhere(env, title: str, assignee: str, needs: tuple[int, ...], operator_said: bool = False) -> int:
    """A task of `assignee` under another project than the one of the other rows."""
    other_parent = env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "operator_said": True, "fields": {
        "level": "project", "for_whom": "the team", "origin": "https://example.test/talk", "parent_id": row_of(env, env.project)["parent_id"],
        "title": "Another project", "owner": "me", "deliverable": "a repo", "done_condition": "merged", "purpose": "to ship",
        "start_planned": "2099-12-01", "due": "2099-12-25"}}).json()["item"]["id"]
    env.project, kept = other_parent, env.project
    row = tab_row(env, title, assignee, needs=needs, operator_said=operator_said)
    env.project = kept
    return row


def test_a_row_of_another_parent_that_nobody_asked_for_is_only_told(world):
    front = front_in_run(world)
    row = row_elsewhere(world, "Elsewhere", CLIENT_TIER_ID, (front,))

    finish(world, front)
    patrol(world)

    assert row_of(world, row)["run"] is None and starts(world, row) == []
    assert len(told(world, "unblocked", row)) == 1


def test_the_words_a_freed_row_was_made_on_do_not_put_it_in(world):
    front = front_in_run(world)
    row = row_elsewhere(world, "On their words", CLIENT_TIER_ID, (front,), operator_said=True)

    finish(world, front)
    patrol(world)

    assert row_of(world, row)["run"] is None and starts(world, row) == []


def test_a_row_put_away_or_waiting_for_the_operator_does_not_start(world):
    front = front_in_run(world)
    away = tab_row(world, "Away", needs=(front,))
    move(world, away, "someday")
    do = tab_row(world, "Theirs", "operator", needs=(front,))

    finish(world, front)
    patrol(world)

    assert row_of(world, away)["state"] == "someday" and row_of(world, away)["run"] is None
    assert row_of(world, do)["run"] is None


def waiting_by_words(env, assignee: str = CLIENT_TIER_ID, **words) -> tuple[int, int]:
    """A front of the run and a row that waits for it by what it says alone, `{front}` standing for its number."""
    front = front_in_run(env)
    row = tab_row(env, "By words", assignee)
    wait(env, row, no_row="written by hand", **{name: value.format(front=front) for name, value in words.items()})
    env.typed.clear()
    return front, row


@pytest.mark.parametrize("words", [
    {"waiting_on": "personal#{front}"},
    {"waiting_on": "#{front}"},
    {"condition": "personal#{front} is in"},
    {"waiting_on": DECK_TIER_ID, "condition": "personal#{front} is in"},
])
def test_a_wait_with_no_line_is_read_by_a_number_with_its_book_or_a_number_alone(world, words):
    front, row = waiting_by_words(world, **words)

    finish(world, front)

    assert started(world, row)


@pytest.mark.parametrize("words", [
    {"condition": "the change #{front} is merged"},
    {"condition": "PR #{front} is merged"},
    {"waiting_on": "after #{front} and a review"},
    {"waiting_on": "a supplier", "condition": "personal#{front} is in"},
    {"waiting_on": "company#{front}"},
])
def test_a_bare_number_in_a_sentence_or_another_party_keeps_the_wait(world, words):
    front, row = waiting_by_words(world, **words)

    finish(world, front)
    patrol(world)

    assert row_of(world, row)["state"] == "waiting" and row_of(world, row)["run"] is None


def test_an_open_row_named_with_its_book_keeps_the_wait_also_of_a_row_with_lines(world):
    front, other = front_in_run(world), tab_row(world, "Other")
    row = tab_row(world, "Waiting", CLIENT_TIER_ID, needs=(front,))
    link = tab_line(world, row, other)
    wait(world, row, waiting_on=f"#{front}", condition=f"personal#{other} too", depends=[front])
    cut(world, link)

    finish(world, front)
    patrol(world)

    assert row_of(world, row)["state"] == "waiting"


def test_sixty_rows_waiting_for_one_are_said_to_their_tier_in_one_message(world):
    front = front_in_run(world)
    rows = [tab_row(world, f"Row {number}", CLIENT_TIER_ID, needs=(front,)) for number in range(60)]
    world.typed.clear()

    finish(world, front)
    patrol(world)

    assert all(started(world, row) for row in rows)
    (tab, text), = [(tab, text) for tab, text in world.typed if tab == "ses_client"]
    assert START in text and all(f"#{row}" in text for row in rows)


def test_rows_freed_with_no_start_keep_their_words_when_the_patrol_sends_them_with_another_notice(world):
    front = screen_row(world, "Not in the run")
    rows = [tab_row(world, f"Behind {number}", CLIENT_TIER_ID, needs=(front,)) for number in range(2)]
    for row in rows:
        wait(world, row, waiting_on=f"#{front}")
    world.typed.clear()
    world.fail["ses_client"] = HTTPException(409, detail={"code": "agent_message_receiver_not_ready", "message": "nothing typed"})
    finish(world, front)
    pending_notice_service.keep_notices(open_books.database_of(next(book for book in read_declarations().books if book.name == "personal")),
                                        [Notice(NoticeKind.OFF_RULE, "ses_client", rows[0], "#2 : missing_field:due")])
    del world.fail["ses_client"]

    pass_minutes(world, 11)
    asyncio.run(notice_sender.resend_owed())

    (text,) = [text for tab, text in world.typed if tab == "ses_client"]
    assert 'kind="unblocked"' in text and 'kind="off_rule"' in text and START not in text
    assert all(f"#{row}" in text for row in rows) and "待ちに戻してください" in text


def test_a_row_deck_closes_by_its_look_at_another_machine_starts_the_next_one(world, monkeypatch):
    front = front_in_run(world)
    behind = tab_row(world, "Behind", CLIENT_TIER_ID, needs=(front,))
    wait(world, behind, waiting_on=f"#{front}")
    book = open_books.database_of(next(book for book in read_declarations().books if book.name == "personal"))
    item_service.update_item(book, HUMAN, front, {"done_check": "peer_has_commit home proj abc1234"})

    async def there(checks):
        return {check: Verdict(True, "home has it") for check in checks}

    monkeypatch.setattr(peer_commit, "ask", there)
    world.typed.clear()

    world.screen.portal.call(check_door.look_in_books)
    assert settled()

    assert row_of(world, front)["state"] == "done"
    assert row_of(world, behind)["state"] == "todo" and row_of(world, behind)["run"] is not None
    (text,) = [text for tab, text in world.typed if tab == "ses_client"]
    assert START in text and f'item="{behind}"' in text


def test_the_close_says_which_rows_come_next_and_their_own_tier_is_not_told_twice(world):
    front = front_in_run(world)
    mine = tab_row(world, "Mine next", needs=(front,))
    theirs = tab_row(world, "Their next", CLIENT_TIER_ID, needs=(front,))
    world.typed.clear()

    answer = finish(world, front)

    assert answer["started_next"] == [{"id": mine, "title": "Mine next", "mine": True}, {"id": theirs, "title": "Their next", "mine": False}]
    assert answer["candidates"] == []
    assert [tab for tab, _ in world.typed] == ["ses_client"]
    patrol(world)
    assert starts(world, mine) == []


def test_a_close_that_starts_nothing_names_the_rows_left_beside_it(world):
    front = screen_row(world, "Not in the run")
    beside = tab_row(world, "Beside")
    tab_row(world, "Theirs beside", CLIENT_TIER_ID)

    answer = finish(world, front)

    assert answer["started_next"] == []
    assert beside in [row["id"] for row in answer["candidates"]] and all(row["title"] != "Theirs beside" for row in answer["candidates"])
    assert row_of(world, beside)["run"] is None


def test_a_row_of_the_closing_tab_that_was_freed_and_not_started_is_named_wherever_it_sits(world):
    front = front_in_run(world)
    elsewhere = row_elsewhere(world, "Mine elsewhere", DECK_TIER_ID, (front,))
    theirs = tab_row(world, "Their next", CLIENT_TIER_ID, needs=(front,))
    world.typed.clear()

    answer = finish(world, front)

    assert [row["id"] for row in answer["started_next"]] == [theirs]
    assert answer["candidates"] == [{"id": elsewhere, "title": "Mine elsewhere"}]
    assert row_of(world, elsewhere)["run"] is None and [tab for tab, _ in world.typed] == ["ses_client"]


def test_a_freed_row_that_also_sits_beside_the_closed_one_is_named_once(world):
    front = screen_row(world, "Not in the run")
    behind = tab_row(world, "Behind", needs=(front,))

    answer = finish(world, front)

    assert answer["started_next"] == [] and [row["id"] for row in answer["candidates"]].count(behind) == 1
