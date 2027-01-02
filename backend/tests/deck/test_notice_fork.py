"""What Deck tells the fork that made or asked a row reaches the tab the fork was made from, open or closed."""
from __future__ import annotations

import asyncio

import pytest

from backend._common.main_tab import note_closing
from backend._common.state import SessionDef
from backend.deck.doors import notice_sender, talk_delivery
from backend.tests.deck.deck_env import AGENT, DECK_TIER, ask_decision, deck_env, wait_for  # noqa: F401
from backend.tests.deck.test_notice_heir import QUESTION, _answer, _told

FORK = "ses_fork"


@pytest.fixture
def asked(deck_env):  # noqa: F811
    """A task whose question a fork of the tab `ses_deck` asked. → the task."""
    deck_env.tabs[FORK] = SessionDef(id=FORK, agent_id=AGENT, title="a side talk", created_at=1, tier=DECK_TIER, parent_id="ses_deck")
    answer = ask_decision(deck_env, QUESTION, tab=FORK)
    assert answer.status_code == 200, answer.text
    return answer.json()["item"]["id"]


def _close_fork(env) -> None:
    note_closing(FORK)
    del env.tabs[FORK]


@pytest.mark.parametrize("closed", [False, True])
def test_the_answer_to_a_fork_s_question_reaches_the_main_tab(deck_env, asked, closed):  # noqa: F811
    if closed:
        _close_fork(deck_env)
    _answer(deck_env, asked)
    assert _told(deck_env, "answered") == ["ses_deck"]


def test_a_fork_that_writes_the_answer_itself_has_nobody_told(deck_env, asked):  # noqa: F811
    answered = deck_env.client.post(f"/deck/items/personal/{asked}/answer", json={"tab": FORK, "answer": "A", "operator_said": True})
    assert answered.status_code == 200, answered.text
    assert wait_for(lambda: not notice_sender._tasks)
    assert _told(deck_env, "answered") == []


@pytest.mark.parametrize("closed", [False, True])
def test_the_words_of_the_sheet_of_a_fork_s_row_go_to_the_main_tab(deck_env, asked, closed):  # noqa: F811
    if closed:
        _close_fork(deck_env)
    chosen = talk_delivery.choose(None, asked, FORK, [], may_place=False, fallback=False)
    assert asyncio.run(chosen) == "ses_deck"
