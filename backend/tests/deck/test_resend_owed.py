"""What the patrol does with the notices still owed: a refused one waits longer after each refusal, and the ones that tell one tab of this machine
something to read go as one message, while what the operator settled and the orders of a run go one by one. A tab the account hold keeps asleep is sent
nothing: what is owed to it stays owed until it may run."""
from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from fastapi import HTTPException

from backend.deck.doors import notice_sender, open_books
from backend.deck.notice import Notice
from backend.deck.rules import run_state
from backend.deck.service import pending_notice_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.vocabulary import NoticeKind
from backend.jsonl.jsonl_predicates import CLIENT_NOTICE_OPENING, operator_words_in
from backend.tests.deck.deck_env import CLIENT_TIER_ID, age_last_tries, deck_env, make_tree  # noqa: F401
from backend.tests.deck.held_env import hold  # noqa: F401

NOT_READY = HTTPException(409, detail={"code": "agent_message_receiver_not_ready", "message": "nothing typed"})
UNCONFIRMED = HTTPException(500, detail={"code": "agent_message_unconfirmed", "message": "may have arrived"})
MINUTE = timedelta(minutes=1)


def _database():
    declaration = next(book for book in read_declarations().books if book.name == "personal")
    return open_books.database_of(declaration)


def _owed() -> list:
    return pending_notice_service.owed_notices(_database())


def _pass() -> int:
    return asyncio.run(notice_sender.resend_owed())


def _keep(*notices: Notice) -> list:
    return pending_notice_service.keep_notices(_database(), list(notices))


def _keep_eight_days_old(*notices: Notice) -> list:
    database = _database()
    at = (database.today() - timedelta(days=8)).isoformat() + "T00:00:00+00:00"
    return pending_notice_service.keep_notices(database, list(notices), at=at)


def _three_for_the_client(env) -> list:
    """Three owed notices that reach the tab `ses_client`, named by its tier and by its id."""
    ids = make_tree(env)
    return _keep(Notice(NoticeKind.UNBLOCKED, CLIENT_TIER_ID, ids["task"], "x"),
                 Notice(NoticeKind.OFF_RULE, "ses_client", ids["project"], "#2 : missing_field:due"),
                 Notice(NoticeKind.DIGEST, CLIENT_TIER_ID, ids["goal"], "Deck の止まっている物のまとめ\n#3 期日 12-10"))


def _refused(env, tries: int = 1) -> None:
    """One notice for `ses_client` that the tab refused `tries` times."""
    ids = make_tree(env)
    (kept,) = _keep(Notice(NoticeKind.UNBLOCKED, CLIENT_TIER_ID, ids["task"], "x"))
    for _ in range(tries):
        pending_notice_service.count_failed_try(_database(), kept.id)


@pytest.mark.parametrize(("tries", "wait"), [(1, 10), (2, 20), (3, 40), (4, 60), (50, 60)])
def test_a_refused_notice_waits_longer_after_each_refusal_and_never_more_than_an_hour(deck_env, tries, wait):
    _refused(deck_env, tries)
    age_last_tries((wait - 1) * MINUTE)
    assert _pass() == 0 and deck_env.typed == []
    age_last_tries((wait + 1) * MINUTE)
    assert _pass() == 1 and [tab for tab, _ in deck_env.typed] == ["ses_client"]


def test_the_notices_for_one_tab_go_as_one_message_oldest_first_and_all_are_delivered(deck_env):
    _three_for_the_client(deck_env)
    assert _pass() == 3 and _owed() == []
    (tab, text), = deck_env.typed
    assert tab == "ses_client"
    assert [text.index(f'kind="{kind}"') for kind in ("unblocked", "off_rule", "digest")] == sorted(
        text.index(f'kind="{kind}"') for kind in ("unblocked", "off_rule", "digest"))
    # every block keeps its own opening line, so that none of them is read as words of the operator
    assert text.count(CLIENT_NOTICE_OPENING) == 3 and operator_words_in(text) == ""
    assert _pass() == 0 and len(deck_env.typed) == 1


def test_all_stay_owed_and_are_counted_when_the_one_message_is_not_taken(deck_env):
    _three_for_the_client(deck_env)
    deck_env.fail["ses_client"] = NOT_READY
    assert _pass() == 0 and [pending.attempts for pending in _owed()] == [1, 1, 1]
    del deck_env.fail["ses_client"]
    assert _pass() == 0 and deck_env.typed == []
    age_last_tries()
    assert _pass() == 3 and len(deck_env.typed) == 1


def test_all_count_as_delivered_when_the_one_message_is_typed_but_not_confirmed(deck_env):
    _three_for_the_client(deck_env)
    deck_env.fail["ses_client"] = UNCONFIRMED
    assert _pass() == 3 and _owed() == []


def test_a_notice_of_a_closed_row_is_left_out_of_the_one_message_and_given_up(deck_env):
    kept = _three_for_the_client(deck_env)
    closed = deck_env.screen.post(f"/deck/operator/items/personal/{kept[0].notice.item_id}/state", json={"to": "cancelled", "reason": "not needed"})
    assert closed.status_code == 200, closed.text
    assert _pass() == 2 and _owed() == []
    (_, text), = [(tab, text) for tab, text in deck_env.typed if tab == "ses_client"]
    assert 'kind="unblocked"' not in text and 'kind="digest"' in text


def test_what_the_operator_settled_and_the_orders_of_a_run_are_not_joined(deck_env):
    ids = make_tree(deck_env)
    _keep(Notice(NoticeKind.UNBLOCKED, "ses_client", ids["task"], "x"), Notice(NoticeKind.ANSWERED, "ses_client", ids["task"]),
          Notice(NoticeKind.DID, "ses_client", ids["task"], "Make the key"),
          run_state.with_start_mark(Notice(NoticeKind.UNBLOCKED, "ses_client", ids["task"], "y")),
          Notice(NoticeKind.RUN_STOP, "ses_client", ids["task"], f";{ids['task']}"),
          Notice(NoticeKind.UNBLOCKED, "ses_client", ids["project"], "z"))
    assert _pass() == 6 and _owed() == []
    together = [text for _, text in deck_env.typed if text.count(CLIENT_NOTICE_OPENING) > 1]
    assert len(deck_env.typed) == 5 and len(together) == 1
    assert together[0].count('kind="unblocked"') == 2 and "実行中の行です" not in together[0]


def test_notices_for_two_tabs_are_two_messages(deck_env):
    ids = make_tree(deck_env)
    _keep(Notice(NoticeKind.UNBLOCKED, "ses_client", ids["task"], "x"), Notice(NoticeKind.UNBLOCKED, "ses_deck", ids["task"], "x"))
    assert _pass() == 2
    assert sorted(tab for tab, _ in deck_env.typed) == ["ses_client", "ses_deck"]


@pytest.mark.parametrize("behind", [NoticeKind.ANSWERED, NoticeKind.UNBLOCKED])
def test_a_notice_delivered_while_the_patrol_was_busy_is_not_typed_again(deck_env, monkeypatch, behind):
    ids = make_tree(deck_env)
    _, later = _keep(Notice(NoticeKind.ANSWERED, "ses_deck", ids["task"]), Notice(behind, "ses_client", ids["task"], "x"))
    typed: list[str] = []

    async def deliver_or_keep(tab_id: str, text: str) -> dict:
        typed.append(tab_id)
        pending_notice_service.mark_delivered(_database(), later.id)  # as the send right after its write would
        return {"ok": True}

    monkeypatch.setattr(notice_sender, "deliver_or_keep", deliver_or_keep)
    assert _pass() == 1 and typed == ["ses_deck"]


def test_the_send_right_after_a_write_is_one_message_for_each_notice(deck_env):
    ids = make_tree(deck_env)

    async def write_and_send() -> None:
        notice_sender.tell("personal", _database(), [Notice(NoticeKind.UNBLOCKED, "ses_client", ids["task"], "x"),
                                                     Notice(NoticeKind.OFF_RULE, "ses_client", ids["project"], "#2 : missing_field:due")])
        await asyncio.gather(*notice_sender._tasks)

    asyncio.run(write_and_send())
    assert [tab for tab, _ in deck_env.typed] == ["ses_client", "ses_client"] and _owed() == []


def test_notices_for_a_held_tab_wait_uncounted_and_go_as_one_message_in_the_first_pass_after_the_hold(deck_env, hold):
    _three_for_the_client(deck_env)
    hold.stop("ses_client")
    assert _pass() == 0 and _pass() == 0 and deck_env.typed == []
    assert [pending.attempts for pending in _owed()] == [0, 0, 0]
    hold.lift()
    assert _pass() == 3 and _owed() == []
    (tab, text), = deck_env.typed
    assert tab == "ses_client" and text.count(CLIENT_NOTICE_OPENING) == 3


def test_the_send_right_after_a_write_leaves_a_held_tab_alone_too(deck_env, hold):
    ids = make_tree(deck_env)
    hold.stop("ses_client")

    async def write_and_send() -> None:
        notice_sender.tell("personal", _database(), [Notice(NoticeKind.ANSWERED, "ses_client", ids["task"])])
        await asyncio.gather(*notice_sender._tasks)

    asyncio.run(write_and_send())
    assert deck_env.typed == [] and [pending.attempts for pending in _owed()] == [0]


def test_a_row_closed_while_its_tab_was_held_is_not_told_after_the_hold(deck_env, hold):
    kept = _three_for_the_client(deck_env)
    hold.stop("ses_client")
    assert _pass() == 0
    closed = deck_env.screen.post(f"/deck/operator/items/personal/{kept[0].notice.item_id}/state", json={"to": "cancelled", "reason": "not needed"})
    assert closed.status_code == 200, closed.text
    hold.lift()
    assert _pass() == 2 and _owed() == []
    (text,) = [text for tab, text in deck_env.typed if tab == "ses_client"]
    assert 'kind="unblocked"' not in text and 'kind="digest"' in text


def test_an_answer_older_than_a_week_waits_out_the_hold_and_goes_in_the_first_pass_after_it(deck_env, hold):
    ids = make_tree(deck_env)
    _keep_eight_days_old(Notice(NoticeKind.ANSWERED, "ses_client", ids["task"]))
    hold.stop("ses_client")
    assert _pass() == 0 and len(_owed()) == 1
    hold.lift()
    assert _pass() == 1 and _owed() == [] and [tab for tab, _ in deck_env.typed] == ["ses_client"]


def test_only_what_waits_for_a_held_tab_outlives_the_week(deck_env, hold):
    ids = make_tree(deck_env)
    held, _, _ = _keep_eight_days_old(Notice(NoticeKind.ANSWERED, "ses_client", ids["task"]), Notice(NoticeKind.ANSWERED, "ses_deck", ids["task"]),
                                      Notice(NoticeKind.UNBLOCKED, "agent_a:tiers/Nowhere", ids["task"], "x"))
    hold.stop("ses_client")
    deck_env.fail["ses_deck"] = NOT_READY
    assert _pass() == 0 and [pending.id for pending in _owed()] == [held.id]


def test_a_notice_still_waiting_after_a_refusal_is_not_given_up_while_its_tab_is_held(deck_env, hold):
    ids = make_tree(deck_env)
    (kept,) = _keep_eight_days_old(Notice(NoticeKind.ANSWERED, "ses_client", ids["task"]))
    pending_notice_service.count_failed_try(_database(), kept.id)
    hold.stop("ses_client")
    assert _pass() == 0 and [pending.id for pending in _owed()] == [kept.id]


def test_an_answer_for_a_closed_tab_is_not_given_up_while_the_tab_that_takes_it_over_is_held(deck_env, hold):
    ids = make_tree(deck_env)
    _keep_eight_days_old(Notice(NoticeKind.ANSWERED, "ses_gone", ids["task"]))
    hold.stop("ses_deck")
    assert _pass() == 0 and len(_owed()) == 1 and deck_env.typed == []
    hold.lift()
    assert _pass() == 1 and [tab for tab, _ in deck_env.typed] == ["ses_deck"]
