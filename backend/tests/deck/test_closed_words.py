"""What the notice of an ended wait says of the rows that were waited for: the first paragraph of the proof of a done row and of the reason of a
cancelled one, to a reader of the book alone, and never the operator's own words."""
from __future__ import annotations

import asyncio
import sqlite3

import pytest

from backend.deck.doors import notice_sender, run_door
from backend.deck.rules.thresholds import CLOSED_WORDS_MAX
from backend.tests.deck.builders import ACTUALS, ESTIMATES
from backend.tests.deck.deck_env import CLIENT_TIER_ID, COMPANY_TIER_ID, DECK_TIER_ID, deck_env, holding_project, wait_for  # noqa: F401
from backend.tests.deck.run_look_env import (
    HELD, NEXT_CHECK, cut, move, pass_minutes, press, screen_row, settled, tab_line, tab_row, wait, world,  # noqa: F401
)

FIRST = "差し戻す: the second case is red https://example.test/run"
SECOND_LINE = "the log is beside it"
REST = "how it was looked at"
EVIDENCE = f"{FIRST}\n{SECOND_LINE}\n\n{REST}"
OPERATOR_WORDS = "no, the colour is wrong https://example.test/screen"
OPERATOR_WROTE = "操作者が言葉を書いています"
READ_FIRST = "の言葉を読み、 進めない中身なら始めずに"
START = "実行中の行です。 始めてください"
SHAPES = ("plain", "start", "released", "together")


def _waiting_for(env, shape: str) -> tuple[int, list[int]]:
    """A row of the Deck tier and the rows of the Client tier that wait for it, so that closing it tells the Client tier in the shape `shape`."""
    front = screen_row(env, "Front")
    if shape == "start":
        press(env, front)
    waiting = [tab_row(env, "Waits", CLIENT_TIER_ID, needs=(front,))]
    if shape == "released":
        wait(env, waiting[0], waiting_on=f"#{front}", depends=[front])
    if shape == "together":
        waiting.append(tab_row(env, "Waits too", CLIENT_TIER_ID, needs=(front,)))
    env.typed.clear()
    return front, waiting


def _done(env, item: int, evidence: str = EVIDENCE) -> None:
    move(env, item, "done", evidence=evidence)


def _screen(env, item: int, to: str, **fields) -> None:
    pass_minutes(env)
    answer = env.screen.post(f"/deck/operator/items/personal/{item}/state", json={"to": to, **fields})
    assert answer.status_code == 200, answer.json()
    assert settled()


def _told(env, tab: str = "ses_client") -> str:
    """The one message typed into the tab."""
    (text,) = [text for typed_to, text in env.typed if typed_to == tab]
    return text


@pytest.mark.parametrize("shape", SHAPES)
def test_the_first_paragraph_of_the_proof_is_said_once_in_every_shape_of_the_notice(world, shape):
    front, _ = _waiting_for(world, shape)

    _done(world, front)

    text = _told(world)
    assert text.count(FIRST) == 1 and SECOND_LINE in text and REST not in text
    assert f"#{front} は済です" in text
    assert (START in text) == (shape == "start")
    if shape == "start":
        assert text.index(FIRST) < text.index(READ_FIRST) < text.index(START)
    else:
        assert READ_FIRST not in text


def test_a_start_after_words_that_do_not_send_the_work_back_asks_for_no_reading(world):
    front, _ = _waiting_for(world, "start")

    _done(world, front, "passed https://example.test/run")

    text = _told(world)
    assert "passed https://example.test/run" in text and START in text and READ_FIRST not in text


@pytest.mark.parametrize("shape", SHAPES)
def test_a_cancelled_row_says_the_first_paragraph_of_its_reason(world, shape):
    front, _ = _waiting_for(world, shape)

    move(world, front, "cancelled", reason="not needed any more\n\nthe long story", operator_said=True)

    text = _told(world)
    assert f"#{front} は取りやめです" in text and "not needed any more" in text and "the long story" not in text


@pytest.mark.parametrize("shape", SHAPES)
def test_what_the_operator_wrote_on_the_screen_is_not_said_only_that_there_are_words(world, shape):
    front, _ = _waiting_for(world, shape)

    _screen(world, front, "done", evidence=OPERATOR_WORDS)

    text = _told(world)
    assert OPERATOR_WORDS not in text and f"#{front} は済です" in text and OPERATOR_WROTE in text
    assert f"tabs deck show {front} --book personal" in text


def test_the_reason_the_operator_cancelled_with_is_not_said(world):
    front, _ = _waiting_for(world, "plain")

    _screen(world, front, "cancelled", reason=OPERATOR_WORDS)

    text = _told(world)
    assert OPERATOR_WORDS not in text and f"#{front} は取りやめです" in text and OPERATOR_WROTE in text


@pytest.mark.parametrize("shape", SHAPES)
def test_a_proof_the_operator_rewrote_after_the_close_counts_as_the_operators_words(world, shape):
    front, _ = _waiting_for(world, shape)
    world.fail["ses_client"] = RuntimeError("not now")
    _done(world, front)
    world.fail.clear()

    _screen(world, front, "done", evidence=OPERATOR_WORDS)
    _age(world)
    _resend(world)

    text = _told(world)
    assert OPERATOR_WORDS not in text and FIRST not in text and OPERATOR_WROTE in text


def test_a_line_an_older_row_keeps_of_the_operators_words_is_not_said(world):
    front, _ = _waiting_for(world, "plain")

    _done(world, front, f"https://example.test/run\noperator said: {OPERATOR_WORDS}")

    text = _told(world)
    assert OPERATOR_WORDS not in text and OPERATOR_WROTE in text


def test_a_close_on_the_screen_with_no_words_says_nothing_of_words(world):
    front, _ = _waiting_for(world, "plain")

    _screen(world, front, "done")

    text = _told(world)
    assert f"#{front} は済です" not in text and OPERATOR_WROTE not in text


def test_words_longer_than_the_line_are_cut_and_the_rest_is_pointed_at(world):
    front, _ = _waiting_for(world, "plain")
    words = "https://example.test/run " + "a" * CLOSED_WORDS_MAX + "END"

    _done(world, front, words)

    text = _told(world)
    assert words[:CLOSED_WORDS_MAX] in text and "END" not in text
    assert f"続きは `tabs deck show {front} --book personal`" in text


def _resend(env) -> None:
    """One pass of the patrol over what is owed."""
    env.screen.portal.call(notice_sender.resend_owed)
    assert settled()


def test_a_row_opened_again_before_the_send_says_no_words(world):
    front, _ = _waiting_for(world, "plain")
    world.fail["ses_client"] = RuntimeError("not now")
    _done(world, front)
    world.fail.clear()
    _screen(world, front, "todo")
    _age(world)

    _resend(world)

    text = _told(world)
    assert FIRST not in text and f"#{front} は済です" not in text


def _age(env) -> None:
    """The patrol tries a refused notice again only after a wait."""
    pass_minutes(env, 120)


def test_two_notices_that_go_as_one_message_say_the_words_of_a_row_once(world):
    front = screen_row(world, "Front")
    other = screen_row(world, "Other")
    tab_row(world, "Waits", CLIENT_TIER_ID, needs=(front,))
    tab_row(world, "Waits for both", CLIENT_TIER_ID, needs=(front, other))
    world.typed.clear()
    world.fail["ses_client"] = RuntimeError("not now")
    _done(world, front)
    _done(world, other, "the other one https://example.test/other")
    world.fail.clear()
    _age(world)

    _resend(world)

    text = _told(world)
    assert text.count("<deck-notice") == 2
    assert text.count(FIRST) == 1 and text.count("the other one https://example.test/other") == 1


def test_a_tab_with_messages_kept_is_sent_no_words_since_a_kept_message_is_not_judged_again(world):
    front, _ = _waiting_for(world, "plain")
    world.tabs["ses_client"].kept_messages = ["an earlier message"]

    _done(world, front)

    assert FIRST not in _told(world) and f"#{front} は済です" not in _told(world)


def test_a_line_cut_that_frees_a_row_says_no_words_of_the_row_that_is_still_open(world):
    front = screen_row(world, "Front")
    waiting = tab_row(world, "Waits", CLIENT_TIER_ID)
    link = tab_line(world, waiting, front)
    world.typed.clear()

    cut(world, link)

    assert "は済です" not in _told(world)


def _company_rows(env, shape: str = "plain") -> int:
    """In the book of the company boundary: a row of the company tier, and the rows of the Client tier that wait for it so that closing it tells that
    tier in the shape `shape`. → the row of the company tier."""
    project = holding_project(env, "ses_company", "company")
    fields = {"level": "task", "parent_id": project, "done_condition": "it works", "start_planned": "2099-12-01", "due": "2099-12-20",
              **ESTIMATES, **ACTUALS}
    front = env.screen.post("/deck/operator/items", json={"book": "company", "fields": {**fields, "title": "Front", "assignee": COMPANY_TIER_ID}})
    assert front.status_code == 200, front.json()
    front_id = front.json()["item"]["id"]
    if shape == "start":
        pass_minutes(env)
        assert env.screen.post(run_door.RUN_PATH, json={"rows": [{"book": "company", "item": front_id}]}).status_code == 200
        assert settled()
    for title in ["Waits", "Waits too"][:2 if shape == "together" else 1]:
        pass_minutes(env)
        waiting = env.client.post("/deck/items", json={"tab": "ses_company", "book": "company", "depends": [front_id], "fields": {
            **fields, "title": title, "assignee": CLIENT_TIER_ID}})
        assert waiting.status_code == 200, waiting.json()
        if shape == "released":
            pass_minutes(env)
            put = env.client.post(f"/deck/items/company/{waiting.json()['item']['id']}/state", json={
                "tab": "ses_company", "to": "waiting", "waiting_on": f"#{front_id}", "next_check": NEXT_CHECK, "hold_reason": HELD})
            assert put.status_code == 200, put.json()
    assert settled()
    env.typed.clear()
    return front_id


def _done_in_company(env, item: int) -> None:
    pass_minutes(env)
    answer = env.client.post(f"/deck/items/company/{item}/state", json={"tab": "ses_company", "to": "done", "evidence": EVIDENCE})
    assert answer.status_code == 200, answer.json()
    assert wait_for(lambda: env.typed) and settled()


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("may_read", [False, True])
def test_the_words_of_a_book_with_a_boundary_are_said_only_to_a_tab_that_may_read_it(world, may_read, shape):
    front = _company_rows(world, shape)
    if may_read:
        world.guard.answer(covers={})

    _done_in_company(world, front)

    text = _told(world)
    assert (FIRST in text) == may_read and (f"#{front} は済です" in text) == may_read
    assert (START in text) == (shape == "start")


def test_a_judgement_that_cannot_be_made_leaves_the_notice_as_it_is_without_the_words(world, monkeypatch):
    async def cannot(caller, declarations=None):
        raise RuntimeError("no judgement")

    front, _ = _waiting_for(world, "plain")
    monkeypatch.setattr("backend.deck.doors.closed_words_door.readable_books", cannot)

    _done(world, front)

    text = _told(world)
    assert FIRST not in text and "全部済か取りやめになりました" in text


def test_a_notice_of_a_tier_that_may_not_read_the_book_is_the_same_as_before_when_joined(world):
    front = _company_rows(world)
    world.fail["ses_client"] = RuntimeError("not now")
    answer = world.client.post(f"/deck/items/company/{front}/state", json={"tab": "ses_company", "to": "done", "evidence": EVIDENCE})
    assert answer.status_code == 200 and settled()
    world.fail.clear()
    other = screen_row(world, "Other")
    tab_row(world, "Waits for other", CLIENT_TIER_ID, needs=(other,))
    world.typed.clear()
    world.fail["ses_client"] = RuntimeError("not now")
    _done(world, other, "the other one https://example.test/other")
    world.fail.clear()
    _age(world)

    _resend(world)

    text = _told(world)
    assert text.count("<deck-notice") == 2 and FIRST not in text and "the other one https://example.test/other" in text
