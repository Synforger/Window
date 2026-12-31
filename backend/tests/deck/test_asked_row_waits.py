"""A row the operator asked for does not wait without a word: a `depends` line that leaves it waiting says why in the same write, and it waits for the operator's
answer only on a question of its own (behind no other row's question, in no wait on the operator without one, by no reason that reads so)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

import backend._common.config as config
from backend.deck.refused import Refused
from backend.deck.rules.answer_wait_words import reads_as_waiting_for_operator
from backend.deck.service import item_service, label_service, link_service, question_service, read_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import OPERATOR, EventKind, LinkKind, State
from backend.tests.deck.builders import ACTUALS, DO_STORY, ESTIMATES, HUMAN, asked_form, build_tree, estimated, tab, task
from backend.tests.deck.deck_env import deck_env, make_tree  # noqa: F401

ALPHA = tab("alpha", "ses_alpha")
SAID = ALPHA.with_operator_said("hold that one for now")
MISSING = ["missing_field:hold_reason"]
ELSEWHERE = ["question_not_on_this_row"]
REASON = "It needs what the other work makes"
ANSWER_WAITED = "The operator has to answer first"
TODAY = "2026-12-01"
LATER = "2026-12-09"
SHARED = "asked together"


def codes(write) -> list[str]:
    with pytest.raises(Refused) as refused:
        write()
    return list(refused.value.codes)


@pytest.fixture
def book(database) -> tuple[DeckDatabase, dict[str, int]]:
    return database, build_tree(database)


def asked(database, ids, **fields) -> int:
    """A task the operator made, of the tier `alpha`, due and starting today."""
    values = {"parent_id": ids["project"], "assignee": "alpha", "start_planned": TODAY, "due": TODAY, **ESTIMATES, **fields}
    return item_service.create_item(database, HUMAN, task(**values)).id


def asking(database, ids) -> int:
    """A row that holds its own question to the operator."""
    item_id = asked(database, ids)
    question_service.ask_item(database, ALPHA, item_id, question="Which one?", recommendation="A", candidates=["A", "B"], due=LATER,
                              **asked_form(["A", "B"]))
    return item_id


def operators(database, ids) -> int:
    """A task of the operator's."""
    return item_service.create_item(database, HUMAN, task(parent_id=ids["project"], assignee=OPERATOR, due=TODAY, start_planned=TODAY)).id


def tie(database, writer, item_id: int, other_id: int, **given):
    return link_service.add_link(database, writer, item_id, LinkKind.DEPENDS, other_id, **given)


def wait(database, writer, item_id: int, **changes):
    return item_service.move_state(database, writer, item_id, State.WAITING, changes={"next_check": LATER, **changes})


def made(database, writer, ids, *, depends=(), needed_by=None, **fields):
    values = {"parent_id": ids["project"], "assignee": "alpha", "start_planned": TODAY, "due": TODAY, "no_depends": not depends,
              "request_text": "please do it", **fields}
    return item_service.make_item(database, writer, estimated(task(**values)), depends=depends, needed_by=needed_by).item


def needed_by_row(database, item_id: int) -> list[int]:
    return [link.other_id for link in read_service.links_of(database, item_id) if link.kind is LinkKind.DEPENDS and link.item_id == item_id]


def hold_events(database, item_id: int) -> list[dict]:
    return [event.payload for event in read_service.events_of(database, item_id)
            if event.kind is EventKind.FIELDS_CHANGED and "hold_reason" in event.payload]


# --- a line says why ---


def test_each_write_that_draws_a_line_to_wait_on_says_why_in_the_same_write(book) -> None:
    database, ids = book
    first, second, other = asked(database, ids), asked(database, ids), asked(database, ids)

    assert codes(lambda: tie(database, ALPHA, first, other)) == MISSING
    assert codes(lambda: item_service.update_item(database, ALPHA, first, {}, depends=[other])) == MISSING
    assert codes(lambda: made(database, ALPHA, ids, depends=[other])) == MISSING
    assert codes(lambda: tie(database, SAID, first, other)) == MISSING  # the operator's words do not stand for the reason
    assert needed_by_row(database, first) == []

    tie(database, ALPHA, first, other, hold_reason=REASON)
    assert read_service.get_item(database, first).hold_reason == REASON
    assert item_service.update_item(database, ALPHA, second, {"hold_reason": REASON}, depends=[other]).item.hold_reason == REASON
    assert made(database, ALPHA, ids, depends=[other], hold_reason=REASON).hold_reason == REASON
    assert hold_events(database, first) == hold_events(database, second)  # the line of the record a `set` writes

    tie(database, ALPHA, first, other)  # the line that is there again draws nothing
    assert codes(lambda: tie(database, ALPHA, first, second)) == MISSING  # a reason written before does not count


def test_a_line_that_leaves_no_asked_for_row_waiting_asks_no_reason(book) -> None:
    database, ids = book
    first, other, at_work, closed = asked(database, ids), asked(database, ids), asked(database, ids), asked(database, ids, **ACTUALS)
    item_service.start_item(database, ALPHA, at_work, "session-one")
    item_service.move_state(database, HUMAN, closed, State.CANCELLED, reason="not needed")

    tie(database, ALPHA, at_work, other)
    tie(database, ALPHA, first, closed)
    link_service.add_link(database, ALPHA, first, LinkKind.DEPENDS, external_db="elsewhere")
    link_service.add_link(database, ALPHA, first, LinkKind.RELATED, other)
    tie(database, ALPHA, ids["task"], other)  # nobody but a tab asked for it
    tie(database, HUMAN, first, other)

    new = made(database, ALPHA, ids, needed_by=first, request_text=None, due=None, start_planned=None)
    assert new.id in needed_by_row(database, first)


def test_a_wait_for_the_operators_hand_asks_no_reason_for_its_line(book) -> None:
    database, ids = book
    first, second, third, theirs = asked(database, ids), asked(database, ids), asked(database, ids), operators(database, ids)

    tie(database, ALPHA, first, theirs)
    item_service.update_item(database, ALPHA, second, {}, depends=[theirs])
    new = made(database, ALPHA, ids, needed_by=third, assignee=OPERATOR, request_text=None, **DO_STORY)

    assert needed_by_row(database, first) == needed_by_row(database, second) == [theirs]
    assert needed_by_row(database, third) == [new.id]
    wait(database, ALPHA, first, waiting_on=OPERATOR, hold_reason=ANSWER_WAITED)  # it waits for their hand, not for an answer


# --- the operator's answer is waited for on the row's own question ---


def test_an_asked_for_row_does_not_wait_behind_another_rows_question(book) -> None:
    database, ids = book
    question, row, at_work = asking(database, ids), asked(database, ids), asked(database, ids)
    item_service.start_item(database, ALPHA, at_work, "session-one")

    assert codes(lambda: tie(database, ALPHA, row, question)) == ELSEWHERE
    assert codes(lambda: tie(database, ALPHA, row, question, hold_reason=REASON)) == ELSEWHERE
    assert codes(lambda: item_service.update_item(database, ALPHA, row, {"hold_reason": REASON}, depends=[question])) == ELSEWHERE
    assert codes(lambda: made(database, ALPHA, ids, depends=[question], hold_reason=REASON)) == ELSEWHERE
    assert needed_by_row(database, row) == [] and read_service.get_item(database, row).hold_reason is None
    tie(database, ALPHA, at_work, question)


def test_a_line_that_is_there_is_looked_at_again_when_the_row_is_held(book) -> None:
    database, ids = book
    row, other = asked(database, ids), asked(database, ids)
    tie(database, ALPHA, row, other, hold_reason=REASON)
    question_service.ask_item(database, ALPHA, other, question="Which one?", recommendation="A", candidates=["A", "B"], due=LATER,
                              **asked_form(["A", "B"]))

    assert codes(lambda: wait(database, ALPHA, row, hold_reason=REASON)) == ELSEWHERE
    assert codes(lambda: item_service.move_state(database, ALPHA, row, State.SOMEDAY, changes={"hold_reason": REASON})) == ELSEWHERE
    assert codes(lambda: item_service.update_item(database, ALPHA, row, {"due": LATER, "hold_reason": REASON})) == ELSEWHERE
    assert item_service.update_item(database, ALPHA, row, {"next_step": "read it again"}).item.state is State.TODO


def test_a_wait_on_the_operator_without_a_question_is_refused_and_one_with_it_is_not(book) -> None:
    database, ids = book
    row, question = asked(database, ids), asking(database, ids)

    assert codes(lambda: wait(database, ALPHA, row, waiting_on=OPERATOR, hold_reason=REASON)) == ELSEWHERE
    assert codes(lambda: made(database, ALPHA, ids, state=State.WAITING, waiting_on=OPERATOR, next_check=LATER, hold_reason=REASON)) == ELSEWHERE
    assert item_service.update_item(database, ALPHA, question, {"due": LATER, "hold_reason": ANSWER_WAITED}).item.due == LATER

    wait(database, ALPHA, row, waiting_on="someone else", hold_reason=REASON)
    assert codes(lambda: item_service.update_item(database, ALPHA, row, {"waiting_on": OPERATOR})) == ELSEWHERE  # the one waited on is changed later


def test_a_reason_that_reads_as_a_wait_for_an_answer_is_refused_on_any_write_that_carries_it(book) -> None:
    database, ids = book
    row = asked(database, ids)
    item_service.start_item(database, ALPHA, row, "session-one")

    assert codes(lambda: item_service.update_item(database, ALPHA, row, {"hold_reason": ANSWER_WAITED})) == ELSEWHERE
    assert item_service.update_item(database, ALPHA, ids["task"], {"hold_reason": ANSWER_WAITED}).item.hold_reason == ANSWER_WAITED


def test_a_write_on_the_operators_words_may_wait_for_them(book) -> None:
    database, ids = book
    row, second, question = asked(database, ids), asked(database, ids), asking(database, ids)

    tie(database, SAID, row, question, hold_reason=ANSWER_WAITED)
    assert wait(database, SAID, second, waiting_on=OPERATOR, hold_reason=ANSWER_WAITED).item.state is State.WAITING


def test_a_row_asked_about_together_with_others_may_wait_behind_their_question_and_still_says_why(book, monkeypatch) -> None:
    database, ids = book
    monkeypatch.setattr(config, "DECK_SHARED_QUESTION_LABELS", [SHARED], raising=False)
    row, question = asked(database, ids), asking(database, ids)
    label_service.add_to_list(database, HUMAN, SHARED, "rows of one question")
    label_service.add_label(database, HUMAN, row, SHARED)

    assert codes(lambda: tie(database, ALPHA, row, question)) == MISSING
    tie(database, ALPHA, row, question, hold_reason=REASON)
    assert needed_by_row(database, row) == [question]


@pytest.mark.parametrize("reason, waiting_on, needs_open_row", [
    ("操作者の返事を待っています", None, False),
    ("操作者の許可が出たら始めます", None, False),
    ("操作者の承認のあとに別の班のタブが直します", "the other tab", True),
    ("The operator has to answer first", None, False),
    ("Held until the operator can decide", None, False),
    ("操作者が決めてから始めます", None, False),
    ("操作者の決めを待っています", None, False),
    ("返事待ちです", None, False),
    ("承認が出るまで待ちます", None, False),
    ("許可が下りるのを待っています", OPERATOR, False),
])
def test_a_reason_that_waits_for_the_operators_answer(reason: str, waiting_on: str | None, needs_open_row: bool) -> None:
    assert reads_as_waiting_for_operator(reason, waiting_on=waiting_on, needs_open_row=needs_open_row)


@pytest.mark.parametrize("reason, waiting_on, needs_open_row", [
    ("始める合図を待っています", None, False),
    ("別の班のタブの返事を待っています", "the other tab", False),
    ("先の直しが済むのを待っています", None, False),
    ("返事が来るのを待っています", None, True),
    ("操作者の画面で読める形にする直しが先です", None, False),
    ("返事は届きました。次の版を待ちます", None, False),
    ("返事の中身を直してから次の版が出るのを待ちます", None, False),
    ("操作者が決めた順に、 後の週でやります", None, False),
    ("操作者の前の決めに沿って、 来週の版に入れます", None, False),
    ("It follows the operator's earlier decision", None, False),
    ("The other side answers next week", None, False),
    ("The cooperator approves it next week", None, False),
])
def test_a_reason_that_does_not(reason: str, waiting_on: str | None, needs_open_row: bool) -> None:
    assert not reads_as_waiting_for_operator(reason, waiting_on=waiting_on, needs_open_row=needs_open_row)


# --- the doors ---


def test_the_doors_take_the_reason_and_the_words_with_a_line_and_show_the_reason_while_the_line_holds(deck_env) -> None:  # noqa: F811
    today, last = date.today().isoformat(), (date.today() + timedelta(days=30)).isoformat()
    deck_env.guard.configure(deck_shared_question_labels=[SHARED])
    goal_id = make_tree(deck_env)["goal"]
    project_id = deck_env.screen.post("/deck/operator/items", json={"book": "personal", "fields": {
        "level": "project", "parent_id": goal_id, "title": "From today", "owner": "operator", "deliverable": "a repo", "done_condition": "merged",
        "purpose": "to ship", "origin": "https://example.test/talk", "start_planned": today, "due": "2099-12-25"}}).json()["item"]["id"]

    def row(title: str) -> int:
        return deck_env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "fields": {
            "level": "task", "parent_id": project_id, "title": title, "assignee": "me", "done_condition": "it works", "no_depends": True,
            "start_planned": today, "due": today, "request_text": "do it", **ESTIMATES}}).json()["item"]["id"]

    def link(item_id: int, other_id: int, **given):
        return deck_env.client.post("/deck/links", json={"tab": "ses_deck", "book": "personal", "item_id": item_id, "kind": "depends",
                                                         "other_id": other_id, **given})

    def shown(item_id: int) -> str | None:
        return deck_env.client.get(f"/deck/items/personal/{item_id}", params={"tab": "ses_deck"}).json()["item"]["hold_reason"]

    held, first, question, grouped = row("Held"), row("First"), row("Question"), row("Grouped")
    refused = link(held, first)
    assert refused.json()["detail"]["params"]["codes"] == MISSING and "depends" in refused.json()["detail"]["message"]
    other_kind = link(held, first, hold_reason=REASON, kind="related")
    assert other_kind.json()["detail"]["params"]["codes"] == ["hold_reason_only_on_depends"]
    assert link(held, first, hold_reason=REASON).status_code == 200
    assert shown(held) == REASON
    assert deck_env.client.post(f"/deck/items/personal/{first}/state", json={
        "tab": "ses_deck", "to": "cancelled", "reason": "not needed", "operator_said": True}).status_code == 200
    assert shown(held) is None

    assert deck_env.client.post(f"/deck/items/personal/{question}/ask", json={
        "tab": "ses_deck", "question": "Which one?", "recommendation": "A", "candidates": ["A", "B"], "due": last,
        **asked_form(["A", "B"])}).status_code == 200
    behind = link(held, question, hold_reason=REASON)
    assert behind.json()["detail"]["params"]["codes"] == ELSEWHERE and "tabs deck ask" in behind.json()["detail"]["message"]
    assert link(held, question, hold_reason=REASON, operator_said=True).status_code == 200
    assert deck_env.client.post("/deck/labels/personal", json={"tab": "ses_deck", "name": SHARED, "note": "one question"}).status_code == 200
    assert deck_env.client.post(f"/deck/items/personal/{grouped}/labels", json={"tab": "ses_deck", "name": SHARED}).status_code == 200
    assert link(grouped, question, hold_reason=REASON).status_code == 200
