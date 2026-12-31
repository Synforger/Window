"""A task of the operator's (a do): what they do with their own hands. It is on their turn while nothing holds it back, it is not a question, it is made with no
recommendation or candidates, an answer can make one beside its task, and it is closed by the operator, by Deck's own look, or by its maker on the operator's words."""
from __future__ import annotations

import pytest

from backend.deck.doors.book_reader import read_rows
from backend.deck.doors.notice_sender import notice_text
from backend.deck.doors.your_turn import read_your_turn
from backend.deck.link import Link
from backend.deck.refused import Refused
from backend.deck.rules.approval_line import has_grounds
from backend.deck.rules.operator_do import DoSpec, is_open_do, made_do_problems
from backend.deck.rules.question_rules import is_open_question
from backend.deck.service import item_service, link_service, question_service, read_service, review_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import LinkKind, NoticeKind, State
from backend.deck.writer import Writer
from backend.tests.deck.builders import ESTIMATES, HUMAN, asked_form, build_tree, estimated, operator_task, tab, task

ALPHA = tab("alpha", "tab-alpha")
OTHER = tab("beta", "tab-beta")
SAID = ALPHA.with_operator_said("I will do it when I am home", quoted=True)
DO = DoSpec(title="Make the key again", due="2026-12-25", done_condition="The new key works", check=None)


def codes(work) -> list[str]:
    with pytest.raises(Refused) as caught:
        work()
    return list(caught.value.codes)


def a_do(database: DeckDatabase, parent: int, **changes) -> int:
    return item_service.create_item(database, ALPHA, operator_task(parent_id=parent, **changes)).id or 0


def ask(database: DeckDatabase, task_id: int) -> None:
    question_service.ask_item(database, ALPHA, task_id, question="Make the key again?", recommendation="Yes", candidates=["Yes", "No"], due="2026-12-24",
                              **asked_form(["Yes", "No"]))


def turn_of(database: DeckDatabase) -> list[tuple[str, str]]:
    return [(entry["item"]["title"], entry["kind"]) for entry in read_your_turn([("personal", database)])["open"]]


def test_a_task_of_the_operator_is_a_do_while_it_is_open_whatever_words_of_a_question_it_holds() -> None:
    do, old = operator_task(id=1), operator_task(id=1, recommendation="yes", candidates=("yes", "no"))
    for row in (do, old):
        assert is_open_do(row, [], {1: row}) and not is_open_question(row)
    for state in (State.DONE, State.CANCELLED, State.PROVISIONAL, State.SOMEDAY):
        assert not is_open_do(do.with_changes(state=state), [], {})
    assert not is_open_do(task(id=1), [], {})
    assert made_do_problems(old) == ["operator_task_takes_no_question"] and made_do_problems(do) == []


def test_a_task_of_the_operator_waits_for_what_it_needs_first_and_for_the_answer_of_a_question_on_it() -> None:
    theirs, first = operator_task(id=1), task(id=2)
    line = Link(LinkKind.DEPENDS, 1, 2)
    assert not is_open_do(theirs, [line], {1: theirs, 2: first})
    for state in (State.DONE, State.CANCELLED):
        assert is_open_do(theirs, [line], {1: theirs, 2: first.with_changes(state=state)})
    asking = theirs.with_changes(state=State.WAITING, waiting_on="operator", question_due="2026-12-24")
    assert not is_open_do(asking, [], {1: asking}) and is_open_question(asking)


def test_a_task_of_the_operator_comes_on_their_turn_when_what_it_needs_is_done_and_the_wait_for_it_is_no_question(database: DeckDatabase) -> None:
    ids = build_tree(database)
    first = item_service.create_item(database, ALPHA, task(parent_id=ids["project"], title="Build", **ESTIMATES)).id or 0
    theirs = a_do(database, ids["project"], title="Check it")
    link_service.add_link(database, ALPHA, theirs, LinkKind.DEPENDS, first)
    link_service.add_link(database, ALPHA, ids["task"], LinkKind.DEPENDS, theirs)
    item_service.update_item(database, ALPHA, ids["task"], {"waiting_on": "operator", "wait_condition": "the check", "next_check": "2099-01-01"})
    item_service.move_state(database, ALPHA, ids["task"], State.WAITING)
    assert turn_of(database) == [], "the check waits for the build, and the wait for the check is not a question"
    item_service.move_state(database, ALPHA, first, State.CANCELLED, reason="not needed")
    assert turn_of(database) == [("Check it", "do")]


def test_a_task_of_the_operator_with_a_question_on_it_is_asked_once_and_not_also_done(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = a_do(database, ids["project"], title="Pay")
    ask(database, row)
    assert turn_of(database) == [("Pay", "question")]


def test_an_answer_makes_a_task_for_the_operator_beside_its_task_tied_as_related_and_the_task_does_not_wait_for_it(database: DeckDatabase) -> None:
    ids = build_tree(database)
    ask(database, ids["task"])
    result = question_service.answer_question(database, SAID, ids["task"], "I will do it at home", operator_does=DO)
    asked = read_service.get_item(database, ids["task"])
    assert (asked.state, asked.waiting_on, asked.answer) == (State.DOING, None, "I will do it at home")
    (made,) = [item for item in read_service.list_items(database) if item.title == "Make the key again"]
    assert (made.parent_id, made.assignee, made.due, made.done_condition, made.counterpart_tab, made.state) == (
        ids["project"], "operator", "2026-12-25", "The new key works", "tab-alpha", State.TODO)
    assert [(link.kind, link.item_id, link.other_id) for link in read_service.list_links(database)] == [(LinkKind.RELATED, ids["task"], made.id)]
    assert result.item.state is State.DOING


def test_a_do_with_no_due_or_done_condition_is_refused_and_the_answer_is_not_written_either(database: DeckDatabase) -> None:
    ids = build_tree(database)
    ask(database, ids["task"])
    bare = DoSpec(title="Make the key again", due=None, done_condition=None)
    assert codes(lambda: question_service.answer_question(database, SAID, ids["task"], "later", operator_does=bare)) == [
        "missing_field:done_condition", "missing_field:due"]
    asked = read_service.get_item(database, ids["task"])
    assert asked.state is State.WAITING and asked.answer is None
    assert [item.id for item in read_service.list_items(database) if item.assignee == "operator"] == []


def test_a_do_made_with_a_check_that_is_not_one_of_the_kinds_is_refused(database: DeckDatabase) -> None:
    ids = build_tree(database)
    ask(database, ids["task"])
    wrong = DoSpec(title="Stop it", due="2026-12-25", done_condition="stopped", check="nonsense x")
    assert codes(lambda: question_service.answer_question(database, SAID, ids["task"], "later", operator_does=wrong)) == ["invalid_check:unknown_kind"]


def test_a_tab_gives_the_operator_a_task_only_with_a_due_day(database: DeckDatabase) -> None:
    ids = build_tree(database)
    bare = operator_task(parent_id=ids["goal"], due=None, start_planned=None)
    assert "missing_field:due" in codes(lambda: item_service.create_item(database, ALPHA, bare))


def test_a_do_is_closed_by_the_operator_and_by_its_maker_only_on_the_operators_words(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = a_do(database, ids["project"])
    assert codes(lambda: item_service.move_state(database, ALPHA, row, State.DONE)) == ["operator_words_required:do"]
    assert codes(lambda: item_service.move_state(database, OTHER, row, State.DONE)) == ["not_the_closer:task"]
    assert item_service.move_state(database, SAID, row, State.DONE).item.state is State.DONE
    second = a_do(database, ids["project"], title="Second")
    assert item_service.move_state(database, HUMAN, second, State.DONE).item.state is State.DONE


# The row is made at 12:00 of a zone nine hours ahead (03:00 UTC): a command is after it only when the two moments, not the two texts, are compared.
MADE_AT = "2026-12-01T12:00:00+09:00"
AFTER, BEFORE = "2026-12-01T03:00:01.000Z", "2026-12-01T02:59:59.000Z"
PROOF = "The new key answers the health check"


def after_a_command() -> Writer:
    """The maker of a do, after the operator ran a command."""
    return ALPHA.with_operator_ran(AFTER)


def a_dated_do(database: DeckDatabase, parent: int, **changes) -> int:
    return item_service.create_item(database, ALPHA, operator_task(parent_id=parent, **changes), at=MADE_AT).id or 0


def done(database: DeckDatabase, writer, row: int, evidence: str | None = PROOF):
    return item_service.move_state(database, writer, row, State.DONE, evidence=evidence)


def test_a_do_is_closed_by_its_maker_on_a_command_the_operator_ran_after_the_row_was_made_and_the_record_keeps_the_time(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = a_dated_do(database, ids["project"])
    assert done(database, after_a_command(), row).item.state is State.DONE
    (moved,) = [event for event in read_service.events_of(database) if event.item_id == row and event.payload.get("to") == "done"]
    assert moved.payload["operator_ran_at"] == "2026-12-01T03:00:01+00:00" and "operator_said" not in moved.payload


@pytest.mark.parametrize("ran_at", [BEFORE, "2026-12-01T11:59:59+09:00", "2026-12-01T03:00:00+00:00", "2026-12-01T03:00:00.900Z", "not a time"])
def test_a_command_that_is_not_after_the_row_was_made_closes_nothing(database: DeckDatabase, ran_at: str) -> None:
    ids = build_tree(database)
    row = a_dated_do(database, ids["project"])
    assert codes(lambda: done(database, ALPHA.with_operator_ran(ran_at), row)) == ["no_operator_command"]


def test_a_command_the_operator_ran_is_no_proof_by_itself_and_closes_only_a_do_of_the_maker(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = a_dated_do(database, ids["project"])
    for evidence in (None, "  "):
        assert codes(lambda: done(database, after_a_command(), row, evidence)) == ["missing_field:done_evidence"]
    assert codes(lambda: done(database, OTHER.with_operator_ran(AFTER), row)) == ["not_the_closer:task"]
    assert codes(lambda: done(database, after_a_command(), ids["task"])) == ["operator_ran_only_on_a_do"]
    human_only = a_dated_do(database, ids["project"], title="Human only", needs_human=True)
    assert codes(lambda: done(database, after_a_command(), human_only)) == ["human_answer_required"]


def test_a_command_the_operator_ran_is_not_their_word(database: DeckDatabase) -> None:
    ids = build_tree(database)
    assert not after_a_command().answers_for_human and not after_a_command().answers_human_row and after_a_command().operator_said is None and not has_grounds(after_a_command())
    assert codes(lambda: item_service.update_item(database, after_a_command(), ids["goal"], {"deadline": "2027-01-31"})) == ["needs_approval:deadline"]
    asked = item_service.create_item(database, SAID, estimated(task(parent_id=ids["project"], title="Asked", hold_reason="its day is set"))).id or 0
    assert codes(lambda: item_service.update_item(database, after_a_command(), asked, {"title": "Another"})) == ["needs_approval:title"]


def test_the_maker_is_told_when_the_operator_closes_a_do_naming_it_with_their_sentence_when_they_wrote_one(database: DeckDatabase) -> None:
    ids = build_tree(database)
    plain, said = a_do(database, ids["project"], title="Plain"), a_do(database, ids["project"], title="Said")
    told = item_service.move_state(database, HUMAN, plain, State.DONE).notices
    assert [(notice.kind, notice.to, notice.detail) for notice in told] == [(NoticeKind.DID, "tab-alpha", "Plain")]
    told = item_service.move_state(database, HUMAN, said, State.DONE, evidence="At home, done").notices
    assert [(notice.kind, notice.to, notice.detail) for notice in told] == [(NoticeKind.DID, "tab-alpha", "Said\nAt home, done")]
    assert notice_text(told[0], "personal").split("\n")[2] == "操作者が『Said』をやったと押しました: At home, done。 中身は `tabs deck show %d --book personal` で読めます" % said
    assert "操作者が『Plain』をやったと押しました。" in notice_text(item_service.move_state(database, HUMAN, a_do(database, ids["project"], title="Plain"), State.DONE).notices[0], "personal")


def test_your_turn_says_what_each_row_asks_the_dos_stay_when_the_task_is_answered_and_the_answered_row_names_them(database: DeckDatabase) -> None:
    ids = build_tree(database)
    ask(database, ids["task"])
    question_service.answer_question(database, SAID, ids["task"], "I will do it at home", operator_does=DO)
    turn = read_your_turn([("personal", database)])
    assert turn_of(database) == [("Make the key again", "do")]
    (answered,) = turn["answered"]
    assert answered["item"]["id"] == ids["task"] and answered["item"]["state"] == "doing"
    assert [row["title"] for row in answered["dos"]] == ["Make the key again"]
    assert turn["count"] == 1


def test_the_rows_of_a_book_say_what_each_asks_as_your_turn_does(database: DeckDatabase) -> None:
    ids = build_tree(database)
    theirs = a_do(database, ids["project"], title="Check it")
    ask(database, ids["task"])

    def said() -> dict[int, str]:
        return {row["id"]: row["turn_kind"] for row in read_rows(database, "personal") if row["turn_kind"] is not None}

    assert said() == {theirs: "do", ids["task"]: "question"}
    assert said() == {entry["item"]["id"]: entry["kind"] for entry in read_your_turn([("personal", database)])["open"]}
    question_service.answer_question(database, SAID, ids["task"], "Yes")
    item_service.move_state(database, HUMAN, theirs, State.DONE)
    assert said() == {}, "an answered row and a done one ask nothing"


def test_a_do_that_is_done_leaves_your_turn_and_is_not_an_answer(database: DeckDatabase) -> None:
    ids = build_tree(database)
    row = a_do(database, ids["project"])
    assert [kind for _title, kind in turn_of(database)] == ["do"]
    item_service.move_state(database, HUMAN, row, State.DONE)
    turn = read_your_turn([("personal", database)])
    assert turn["open"] == [] and turn["answered"] == []


def a_row(ids: dict[str, int], **changes):
    return task(parent_id=ids["project"], title=changes.pop("title", "A row"), **ESTIMATES, actual_head_pct=0.1, actual_children_pct=0.0, actual_hours=0.1, **changes)


def test_a_task_the_operator_asked_for_that_someone_else_did_is_news_until_seen_and_for_fourteen_days(database: DeckDatabase) -> None:
    ids = build_tree(database)
    on_their_words = ALPHA.with_operator_said("Please write the note")
    asked = item_service.create_item(database, on_their_words, a_row(ids, request_text="Please write the note", hold_reason="its day is set")).id
    item_service.move_state(database, ALPHA, asked, State.DOING)
    item_service.move_state(database, ALPHA, asked, State.DONE, evidence="Written https://example.test/proof")
    (news,) = read_your_turn([("personal", database)])["news"]
    assert news["item"]["id"] == asked and read_your_turn([("personal", database)])["count"] == 0, "a row done is only looked at"
    review_service.look_at_changes(database, HUMAN, [news["event_id"]], how="seen")
    assert read_your_turn([("personal", database)])["news"] == []


def test_a_text_only_a_tab_wrote_does_not_make_a_done_row_news(database: DeckDatabase) -> None:
    ids = build_tree(database)
    written = item_service.create_item(database, ALPHA, a_row(ids, request_text="Please write the note", hold_reason="its day is set")).id
    item_service.move_state(database, ALPHA, written, State.DOING)
    item_service.move_state(database, ALPHA, written, State.DONE, evidence="Written https://example.test/proof")
    assert read_your_turn([("personal", database)])["news"] == []


def test_a_row_without_the_operators_words_or_done_by_the_operator_is_no_news(database: DeckDatabase) -> None:
    ids = build_tree(database)
    plain = item_service.create_item(database, ALPHA, a_row(ids)).id
    own = item_service.create_item(database, ALPHA, a_row(ids, request_text="Please", hold_reason="its day is set")).id
    for row in (plain, own):
        item_service.move_state(database, ALPHA, row, State.DOING)
    item_service.move_state(database, ALPHA, plain, State.DONE, evidence="Written https://example.test/proof")
    item_service.move_state(database, HUMAN, own, State.DONE, evidence="I did it https://example.test/proof")
    assert read_your_turn([("personal", database)])["news"] == []
