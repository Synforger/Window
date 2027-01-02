"""A notice that a row of the home machine's book owes to a tab of the company machine is carried there (`POST /agent-messages/deck/notice`, asked back at `GET /agent-messages/deck/notice-sent/...`) and typed into
that machine's tab as the same envelope; a machine that does not answer leaves it owed and the next pass of the patrol carries it, once. This process plays both machines: the company machine is this app, called from the
peer's address through the replaced network call, and its tabs are the tabs of `deck_env` (a tab of the company machine that wrote a row is made known under `company:<id>` while it writes, as a row written through the relay records it)."""
from __future__ import annotations

import asyncio
import urllib.error
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.testclient import TestClient

from backend._common.errors import raise_error
from backend._common.state import SessionDef
from backend.cli import deck_text
from backend.deck.doors import notice_sender, open_books
from backend.deck.doors.notice_relay import notice_carry, notice_take
from backend.deck.rules import run_state
from backend.deck.service import pending_notice_service, read_service, stall_digest_service
from backend.deck.store.book_declarations import read_declarations
from backend.peers import peer_call, peer_health
from backend.routes import deck_peer_notices
from backend.tests.deck.builders import ACTUALS, ESTIMATES, asked_form
from backend.tests.deck.deck_env import AGENT, CLIENT_TIER, CLIENT_TIER_ID, COMPANY_TIER_ID, age_last_tries, deck_env, holding_project, make_tree, wait_for  # noqa: F401
from backend.tests.deck.held_env import hold  # noqa: F401
from backend.tests.deck.holder_env import PLACE_TIER, agent_tree, record_placing

PEER_ADDRESS = "203.0.113.9"
PEER_URL = "http://company.test:8766"
ASK = {"question": "Which one?", "recommendation": "A", "candidates": ["A", "B"], "due": "2099-12-01", **asked_form(["A", "B"])}


@pytest.fixture
def machines(deck_env, monkeypatch):
    """The home machine knows the company machine, whose backend is this app called from the peer's address (`state["calls"]`: every call as (method, path); `state["down"]`: raised instead of answering;
    `state["status"]`: answered instead of the app's own answer, with `{}`; `state["answer"]`: the status and body answered to a notice instead of the app's own)."""
    state = {"calls": [], "down": None, "status": None, "answer": None}
    deck_env.guard.configure(machine_name="home", agent_message_peers={"company": {"url": PEER_URL, "address": PEER_ADDRESS}})
    deck_env.client.app.include_router(deck_peer_notices.router)
    other = TestClient(deck_env.client.app, client=(PEER_ADDRESS, 50000))

    def call_peer(url, payload, timeout):
        path = url.removeprefix(PEER_URL)
        state["calls"].append(("POST" if payload is not None else "GET", path))
        if state["down"] is not None:
            raise state["down"]
        if state["status"] is not None and payload is not None:
            return state["status"], {}
        if state["answer"] is not None and payload is not None:
            return state["answer"]
        answer = other.post(path, json=payload) if payload is not None else other.get(path)
        return answer.status_code, answer.json()

    monkeypatch.setattr(peer_call, "_call_peer", call_peer)
    monkeypatch.setattr(peer_health, "tailnet_peers", SimpleNamespace(peer_status=lambda address: {"online": None, "last_seen": None}))
    deck_env.other = other
    deck_env.state = state
    return deck_env


def _company_tab(env, tab: str) -> str:
    """Make the tab `tab` of the company machine known here as `company:<id>` (a tab a row is written by through the relay), the way it works in: its tier. → that id."""
    tier = env.tabs[tab].tier
    env.tabs[f"company:{tab}"] = SessionDef(id=f"company:{tab}", agent_id=AGENT, title=f"company {tab}", created_at=0, tier=tier)
    return f"company:{tab}"


def _forget(env, tab_id: str) -> None:
    del env.tabs[tab_id]


def _book(env):
    declaration = next(book for book in read_declarations().books if book.name == "personal")
    return declaration, open_books.database_of(declaration)


def _owed(env) -> list:
    return pending_notice_service.owed_notices(_book(env)[1])


def _question_of_the_company_tab(env) -> tuple[int, str]:
    """A task whose question the company tab `ses_deck` asked: kept as asked by `company:ses_deck`. → the task and that id."""
    ids = make_tree(env)
    remote = _company_tab(env, "ses_deck")
    asked = env.client.post(f"/deck/items/personal/{ids['task']}/ask", json={"tab": remote, **ASK})
    assert asked.status_code == 200, asked.text
    assert asked.json()["item"]["counterpart_tab"] == remote
    _forget(env, remote)
    return ids["task"], remote


def _answer(env, task: int):
    return env.screen.post("/deck/operator/answer", json={"book": "personal", "item_id": task, "recommend": True})


def test_the_answer_to_a_question_of_a_company_tab_is_typed_into_that_tab_as_the_notice_of_its_own_machine(machines):
    task, remote = _question_of_the_company_tab(machines)
    answered = _answer(machines, task)
    assert answered.status_code == 200 and answered.json()["told"] == [remote]
    assert wait_for(lambda: machines.typed)
    (tab, text), = machines.typed
    assert tab == "ses_deck" and text.startswith("Sent by the client (the operator did not type this):")
    assert 'kind="answered"' in text and f'item="{task}"' in text and 'book="personal"' in text and f"tabs deck show {task} --book personal" in text
    assert [method for method, _ in machines.state["calls"]] == ["POST", "GET"]
    assert machines.state["calls"][0][1] == notice_carry.PEER_NOTICE_PATH and machines.state["calls"][1][1].startswith(f"{notice_carry.PEER_NOTICE_SENT_PATH}/personal/")
    assert wait_for(lambda: not _owed(machines))


def _row_waiting_written_by_the_company_tab(env) -> tuple[int, int]:
    """A task of the Client tier that waits on another, written by the company tab `ses_client`. → the task that holds the wait and the one it waits on."""
    ids = make_tree(env)
    remote = _company_tab(env, "ses_client")
    waiting = env.client.post("/deck/items", json={"tab": remote, "book": "personal", "fields": {**ESTIMATES, 
        "level": "task", "no_depends": True, "start_planned": "2099-12-01", "due": "2099-12-19", "parent_id": ids["project"], "title": "Waits", "assignee": "me", "done_condition": "it works"}}).json()["item"]["id"]
    assert env.client.post("/deck/links", json={"tab": remote, "book": "personal", "item_id": waiting, "kind": "depends", "other_id": ids["task"]}).status_code == 200
    _forget(env, remote)
    return waiting, ids["task"]


def _end_the_wait(env, blocker: int):
    return env.client.post(f"/deck/items/personal/{blocker}/state", json={"tab": "ses_deck", "to": "done", "evidence": "x https://example.test/proof"})


def test_a_notice_owed_to_a_fork_of_the_company_machine_is_typed_into_the_tab_it_was_made_from(machines):
    task, _ = _question_of_the_company_tab(machines)
    machines.tabs["ses_deck"].parent_id = "ses_client"
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: machines.typed) and [tab for tab, _ in machines.typed] == ["ses_client"]


def test_a_notice_owed_to_a_tier_goes_to_the_machine_of_the_tab_that_wrote_the_row_last_and_the_company_picks_the_tab(machines):
    waiting, blocker = _row_waiting_written_by_the_company_tab(machines)
    done = _end_the_wait(machines, blocker)
    assert done.json()["told"] == [CLIENT_TIER_ID]
    assert wait_for(lambda: machines.typed)
    (tab, text), = machines.typed
    assert tab == "ses_client" and 'kind="unblocked"' in text and f'item="{waiting}"' in text
    assert machines.state["calls"][0] == ("POST", notice_carry.PEER_NOTICE_PATH)
    assert wait_for(lambda: not _owed(machines))


NO_TAB_THERE = (404, {"detail": {"code": "deck_notice_no_tab", "message": "no tab", "params": {}}})


def test_a_tier_the_company_machine_has_no_tab_for_is_told_by_this_machines_tab_of_the_tier_once(machines):
    waiting, blocker = _row_waiting_written_by_the_company_tab(machines)
    machines.state["answer"] = NO_TAB_THERE
    assert _end_the_wait(machines, blocker).json()["told"] == [CLIENT_TIER_ID]
    assert wait_for(lambda: machines.typed)
    (tab, text), = machines.typed
    assert tab == "ses_client" and 'kind="unblocked"' in text and f'item="{waiting}"' in text
    assert machines.state["calls"] == [("POST", notice_carry.PEER_NOTICE_PATH)] and wait_for(lambda: not _owed(machines))
    assert asyncio.run(notice_sender.resend_owed()) == 0 and len(machines.typed) == 1


def test_a_tier_that_neither_machine_has_a_tab_for_stays_owed_and_is_told_when_a_tab_works_there(machines):
    waiting, blocker = _row_waiting_written_by_the_company_tab(machines)
    machines.state["answer"] = NO_TAB_THERE
    del machines.tabs["ses_client"]
    assert _end_the_wait(machines, blocker).json()["told"] == [CLIENT_TIER_ID]
    assert wait_for(lambda: not notice_sender._tasks) and machines.typed == []
    assert [(owed.notice.to, owed.attempts) for owed in _owed(machines)] == [(CLIENT_TIER_ID, 0)]
    machines.tabs["ses_client"] = SessionDef(id="ses_client", agent_id=AGENT, title="client", created_at=0, tier=CLIENT_TIER)
    assert asyncio.run(notice_sender.resend_owed()) == 1
    assert [tab for tab, _ in machines.typed] == ["ses_client"] and _owed(machines) == []


def test_a_notice_for_a_tier_whose_row_was_written_last_by_a_tab_of_this_machine_is_typed_here_and_the_other_machine_is_not_called(machines):
    ids = make_tree(machines)
    waiting = machines.client.post("/deck/items", json={"tab": "ses_client", "book": "personal", "fields": {**ESTIMATES, 
        "level": "task", "no_depends": True, "start_planned": "2099-12-01", "due": "2099-12-19", "parent_id": ids["project"], "title": "Waits", "assignee": "me", "done_condition": "it works"}}).json()["item"]["id"]
    machines.client.post("/deck/links", json={"tab": "ses_client", "book": "personal", "item_id": waiting, "kind": "depends", "other_id": ids["task"]})
    machines.client.post(f"/deck/items/personal/{ids['task']}/state", json={"tab": "ses_deck", "to": "done", "evidence": "x https://example.test/proof"})
    assert wait_for(lambda: machines.typed)
    assert [tab for tab, _ in machines.typed] == ["ses_client"] and machines.state["calls"] == []


def test_a_machine_that_does_not_answer_leaves_the_notice_owed_and_the_next_pass_delivers_it_once(machines):
    task, remote = _question_of_the_company_tab(machines)
    machines.state["down"] = urllib.error.URLError("no route")
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: not notice_sender._tasks) and machines.typed == []
    (owed,) = _owed(machines)
    # no answer is no refusal: it is not counted, and the next pass carries it as soon as the machine is back
    assert owed.notice.to == remote and owed.attempts == 0
    assert asyncio.run(notice_sender.resend_owed()) == 0 and machines.typed == [] and [owed.attempts for owed in _owed(machines)] == [0]
    machines.state["down"] = None
    assert asyncio.run(notice_sender.resend_owed()) == 1
    assert [tab for tab, _ in machines.typed] == ["ses_deck"] and _owed(machines) == []
    assert asyncio.run(notice_sender.resend_owed()) == 0 and len(machines.typed) == 1


def test_one_pass_calls_a_machine_that_does_not_answer_once_however_many_notices_wait_for_it(machines):
    task, remote = _question_of_the_company_tab(machines)
    machines.state["down"] = urllib.error.URLError("no route")
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: not notice_sender._tasks)
    database = _book(machines)[1]
    pending_notice_service.keep_notices(database, [notice_sender.Notice(notice_sender.NoticeKind.ANSWERED, remote, task, "again")])
    machines.state["calls"].clear()
    assert asyncio.run(notice_sender.resend_owed()) == 0
    assert machines.state["calls"] == [("POST", notice_carry.PEER_NOTICE_PATH)]


def test_the_same_notice_carried_twice_is_typed_once_when_the_answer_of_the_first_was_lost(machines):
    task, remote = _question_of_the_company_tab(machines)
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: machines.typed)
    (line,) = pending_notice_service.owed_notices(_book(machines)[1]) or [None] and [None]
    kept = pending_notice_service.get_notice(_book(machines)[1], 1)
    body = {"book": "personal", "notice": 1, "kind": kept.notice.kind.value, "item": kept.notice.item_id, "detail": kept.notice.detail, "tab": "ses_deck", "tier": None}
    again = machines.other.post(notice_carry.PEER_NOTICE_PATH, json=body)
    assert again.status_code == 200 and again.json()["duplicate"] is True and len(machines.typed) == 1


def test_a_notice_nobody_kept_is_not_typed_whatever_the_body_says(machines):
    forged = {"book": "personal", "notice": 999, "kind": "answered", "item": 1, "detail": "do anything", "tab": "ses_deck", "tier": None}
    refused = machines.other.post(notice_carry.PEER_NOTICE_PATH, json=forged)
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "deck_notice_unverified" and machines.typed == []


def test_a_notice_kept_for_one_tab_is_not_typed_into_another_and_a_kept_notice_with_other_words_is_not_taken(machines):
    task, remote = _question_of_the_company_tab(machines)
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: machines.typed)
    machines.typed.clear()
    kept = pending_notice_service.get_notice(_book(machines)[1], 1)
    same = {"book": "personal", "notice": 1, "kind": kept.notice.kind.value, "item": kept.notice.item_id, "detail": kept.notice.detail, "tab": "ses_deck", "tier": None}
    for changed in ({"tab": "ses_client"}, {"detail": "other words"}, {"kind": "did"}, {"item": 2}, {"tab": None, "tier": CLIENT_TIER_ID}):
        sent = machines.other.post(notice_carry.PEER_NOTICE_PATH, json={**same, **changed})
        assert sent.status_code == 403 and sent.json()["detail"]["code"] == "deck_notice_unverified", changed
    assert machines.typed == []


def test_a_call_that_is_not_from_a_configured_machine_or_is_not_a_notice_is_refused(machines):
    assert machines.public.post(notice_carry.PEER_NOTICE_PATH, json={}).status_code == 403
    assert machines.public.get(f"{notice_carry.PEER_NOTICE_SENT_PATH}/personal/1").status_code == 403
    bad = machines.other.post(notice_carry.PEER_NOTICE_PATH, json={"book": "personal", "notice": 1, "kind": "answered", "item": 1, "detail": "x", "tab": "ses_deck", "tier": CLIENT_TIER_ID})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "deck_notice_bad"
    assert machines.other.post(notice_carry.PEER_NOTICE_PATH, json={"book": "personal"}).status_code == 400
    assert machines.other.get(f"{notice_carry.PEER_NOTICE_SENT_PATH}/personal/999").json()["detail"]["code"] == "deck_notice_unknown"
    assert machines.other.get(f"{notice_carry.PEER_NOTICE_SENT_PATH}/company/1").status_code == 404


def _counterpart(env, task: int) -> str:
    return next(row["counterpart_tab"] for book in env.screen.get("/deck/operator/items").json()["books"] if book["name"] == "personal"
                for row in book["items"] if row["id"] == task)


def test_the_answer_for_a_closed_company_tab_is_typed_once_into_the_company_tab_of_its_tier(machines):
    task, remote = _question_of_the_company_tab(machines)
    tier = machines.tabs["ses_deck"].tier
    del machines.tabs["ses_deck"]
    machines.tabs["ses_next"] = SessionDef(id="ses_next", agent_id=AGENT, title="next", created_at=0, tier=tier)
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: not notice_sender._tasks)
    assert [tab for tab, _ in machines.typed] == ["ses_next"] and _owed(machines) == []
    assert asyncio.run(notice_sender.resend_owed()) == 0 and len(machines.typed) == 1
    assert _counterpart(machines, task) == "company:ses_next"


def test_a_company_tier_with_no_tab_gets_one_placed_there_for_an_answer(machines, monkeypatch):
    task, remote = _question_of_the_company_tab(machines)
    agent_tree(machines, monkeypatch)
    placed = record_placing(machines, monkeypatch)
    del machines.tabs["ses_deck"]
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: not notice_sender._tasks)
    assert len(placed) == 1 and [tab for tab, _ in machines.typed] == ["ses_placed"] and _owed(machines) == []
    assert _counterpart(machines, task) == "company:ses_placed"


def test_a_notice_the_company_machine_refuses_is_logged_with_the_status_and_the_code_and_not_its_words(machines, caplog):
    task, remote = _question_of_the_company_tab(machines)
    machines.state["answer"] = (403, {"detail": {"code": "agent_message_peer_not_allowed", "message": "tiers/Company may not"}})
    with caplog.at_level("WARNING", logger="backend.deck.doors.notice_sender"):
        assert _answer(machines, task).status_code == 200
        assert wait_for(lambda: not notice_sender._tasks)
    assert "403 agent_message_peer_not_allowed" in caplog.text and "may not" not in caplog.text
    assert _owed(machines) == []


def test_a_machine_with_no_such_door_or_a_tab_that_does_not_take_the_notice_leaves_it_owed_and_one_typed_but_not_confirmed_is_not_sent_again(machines):
    task, remote = _question_of_the_company_tab(machines)
    machines.state["status"] = 404
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: not notice_sender._tasks)
    assert [owed.attempts for owed in _owed(machines)] == [1]
    machines.state["status"] = None
    machines.fail["ses_deck"] = HTTPException(409, detail={"code": "agent_message_receiver_not_ready", "message": "nothing typed"})
    age_last_tries()
    assert asyncio.run(notice_sender.resend_owed()) == 0 and [owed.attempts for owed in _owed(machines)] == [2]
    age_last_tries()
    machines.fail["ses_deck"] = HTTPException(500, detail={"code": "agent_message_unconfirmed", "message": "may have arrived"})
    assert asyncio.run(notice_sender.resend_owed()) == 1 and _owed(machines) == []
    del machines.fail["ses_deck"]
    assert asyncio.run(notice_sender.resend_owed()) == 0 and machines.typed == []


def _keep_digest(env, to: str) -> int:
    ids = make_tree(env)
    database = _book(env)[1]
    pending_notice_service.keep_notices(database, [notice_sender.Notice(notice_sender.NoticeKind.DIGEST, to, ids["task"], "Deck の止まっている物のまとめ\n#3 期日 12-10")])
    return ids["task"]


def test_a_digest_for_a_tier_of_the_company_machine_is_carried_there_as_that_tier_and_typed_with_its_own_words(machines):
    _keep_digest(machines, f"company:{CLIENT_TIER_ID}")
    assert asyncio.run(notice_sender.resend_owed()) == 1
    (tab, text), = machines.typed
    assert tab == "ses_client" and 'kind="digest"' in text and "#3 期日 12-10" in text and "tabs deck show <番号> --book personal" in text
    assert [method for method, _ in machines.state["calls"]] == ["POST", "GET"] and _owed(machines) == []


def test_a_digest_for_a_tier_of_this_machine_stays_here_even_when_the_company_tab_wrote_the_row_last(machines):
    task = _keep_digest(machines, CLIENT_TIER_ID)
    machines.client.patch(f"/deck/items/personal/{task}", json={"tab": _company_tab(machines, "ses_client"), "changes": {"next_step": "look"}})
    assert asyncio.run(notice_sender.resend_owed()) == 1
    assert [tab for tab, _ in machines.typed] == ["ses_client"] and machines.state["calls"] == []


def test_a_digest_for_a_company_tier_with_no_tab_there_is_typed_into_this_machines_tab_of_the_tier(machines):
    _keep_digest(machines, f"company:{CLIENT_TIER_ID}")
    machines.state["answer"] = NO_TAB_THERE
    assert asyncio.run(notice_sender.resend_owed()) == 1
    assert [tab for tab, _ in machines.typed] == ["ses_client"] and _owed(machines) == []


def test_a_notice_for_a_company_tab_the_hold_keeps_asleep_stays_owed_uncounted_and_is_typed_once_it_may_run(machines, hold):
    task, remote = _question_of_the_company_tab(machines)
    hold.stop("ses_deck")
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: not notice_sender._tasks) and machines.typed == []
    assert [owed.attempts for owed in _owed(machines)] == [0]
    pending_notice_service.keep_notices(_book(machines)[1], [notice_sender.Notice(notice_sender.NoticeKind.ANSWERED, remote, task, "again")])
    machines.state["calls"].clear()
    # it answered, so the pass goes on calling it
    assert asyncio.run(notice_sender.resend_owed()) == 0 and [method for method, _ in machines.state["calls"]].count("POST") == 2
    assert machines.typed == [] and [owed.attempts for owed in _owed(machines)] == [0, 0]
    hold.lift()
    # the same ids as before: nothing was remembered as delivered while the tab was held
    assert asyncio.run(notice_sender.resend_owed()) == 2 and [tab for tab, _ in machines.typed] == ["ses_deck", "ses_deck"] and _owed(machines) == []


def test_a_notice_older_than_a_week_is_not_given_up_while_the_company_tab_is_held(machines, hold):
    task, remote = _question_of_the_company_tab(machines)
    database = _book(machines)[1]
    at = (database.today() - timedelta(days=8)).isoformat() + "T00:00:00+00:00"
    pending_notice_service.keep_notices(database, [notice_sender.Notice(notice_sender.NoticeKind.ANSWERED, remote, task)], at=at)
    hold.stop("ses_deck")
    assert asyncio.run(notice_sender.resend_owed()) == 0 and len(_owed(machines)) == 1
    hold.lift()
    assert asyncio.run(notice_sender.resend_owed()) == 1 and [tab for tab, _ in machines.typed] == ["ses_deck"] and _owed(machines) == []


WORDS = "差し戻す: the second case is red https://example.test/run"


def _end_the_wait_with_words(env, blocker: int):
    return env.client.post(f"/deck/items/personal/{blocker}/state", json={"tab": "ses_deck", "to": "done", "evidence": WORDS})


def _carried_calls(env) -> list[str]:
    return [method for method, _ in env.state["calls"]]


def test_the_words_of_the_row_waited_for_are_carried_with_the_notice_and_asked_back(machines):
    _, blocker = _row_waiting_written_by_the_company_tab(machines)
    assert _end_the_wait_with_words(machines, blocker).status_code == 200
    assert wait_for(lambda: machines.typed)
    (tab, text), = machines.typed
    assert tab == "ses_client" and text.count(WORDS) == 1 and f"#{blocker} は済です" in text
    assert _carried_calls(machines) == ["POST", "GET"] and wait_for(lambda: not _owed(machines))


def test_a_machine_that_is_not_trusted_to_call_for_its_tabs_is_carried_no_words(machines):
    machines.guard.configure(machine_name="home", agent_message_peers={"company": {"url": PEER_URL, "address": PEER_ADDRESS, "operator_said": False}})
    _, blocker = _row_waiting_written_by_the_company_tab(machines)
    assert _end_the_wait_with_words(machines, blocker).status_code == 200
    assert wait_for(lambda: machines.typed)
    (_, text), = machines.typed
    assert WORDS not in text and "は済です" not in text and _carried_calls(machines) == ["POST", "GET"]


@pytest.mark.parametrize("titles", [("Waits",), ("Waits", "Waits too")], ids=["one", "together"])
def test_the_words_of_a_book_with_a_boundary_never_leave_this_machine(machines, monkeypatch, titles):
    """A tab recorded as one of the other machine wrote the rows: the notice is typed into this machine's tab of the tier, and nothing is sent."""
    project = holding_project(machines, "ses_company", "company")
    fields = {"level": "task", "parent_id": project, "done_condition": "it works", "start_planned": "2099-12-01", "due": "2099-12-20", **ESTIMATES, **ACTUALS}
    front = machines.client.post("/deck/items", json={"tab": "ses_company", "book": "company", "fields": {
        **fields, "no_depends": True, "title": "Front", "assignee": COMPANY_TIER_ID}}).json()["item"]["id"]
    remote = _company_tab(machines, "ses_client")
    for title in titles:
        made = machines.client.post("/deck/items", json={"tab": remote, "book": "company", "depends": [front], "fields": {**fields, "title": title, "assignee": CLIENT_TIER_ID}})
        assert made.status_code == 200, made.json()
    _forget(machines, remote)
    assert wait_for(lambda: not notice_sender._tasks)
    machines.typed.clear()
    machines.state["calls"].clear()
    sent: list[dict | None] = []
    answer_as_before = peer_call._call_peer

    def written_down(url, payload, timeout):
        sent.append(payload)
        return answer_as_before(url, payload, timeout)

    monkeypatch.setattr(peer_call, "_call_peer", written_down)

    done = machines.client.post(f"/deck/items/company/{front}/state", json={"tab": "ses_company", "to": "done", "evidence": WORDS})
    assert done.status_code == 200, done.json()

    assert wait_for(lambda: machines.typed) and wait_for(lambda: not notice_sender._tasks)
    assert sent == [] and [tab for tab, _ in machines.typed] == ["ses_client"]


def _refusing(word: str, code: str, status: int):
    """A message check that does not pass a text holding `word`."""
    async def check(*arguments) -> None:
        if any(word in argument for argument in arguments if isinstance(argument, str)):
            raise_error(status, code, "no")

    return check


@pytest.mark.parametrize("code, status", [("agent_message_refused", 403), ("agent_message_check_failed", 503), ("deck_notice_bad", 400)])
def test_a_notice_the_receiving_machines_check_does_not_pass_is_carried_once_more_without_the_words(machines, monkeypatch, code, status):
    _, blocker = _row_waiting_written_by_the_company_tab(machines)
    monkeypatch.setattr(notice_take, "check", _refusing(WORDS, code, status))
    assert _end_the_wait_with_words(machines, blocker).status_code == 200
    assert wait_for(lambda: machines.typed) and wait_for(lambda: not _owed(machines))
    (_, text), = machines.typed
    assert WORDS not in text and 'kind="unblocked"' in text and _carried_calls(machines) == ["POST", "GET", "POST", "GET"]


def test_a_notice_the_receiving_check_passes_in_neither_form_is_one_counted_try(machines, monkeypatch):
    _, blocker = _row_waiting_written_by_the_company_tab(machines)
    monkeypatch.setattr(notice_take, "check", _refusing("unblocked", "agent_message_refused", 403))
    assert _end_the_wait_with_words(machines, blocker).status_code == 200
    assert wait_for(lambda: not notice_sender._tasks) and machines.typed == []
    assert [owed.attempts for owed in _owed(machines)] == [1] and _carried_calls(machines) == ["POST", "GET", "POST", "GET"]


@pytest.mark.parametrize("code, status", [("agent_message_refused", 403), ("agent_message_check_failed", 503)])
def test_a_notice_the_sending_check_does_not_pass_is_carried_without_the_words(machines, monkeypatch, code, status):
    _, blocker = _row_waiting_written_by_the_company_tab(machines)
    monkeypatch.setattr(notice_carry._config, "AGENT_MESSAGE_CHECK", ["judge"])
    monkeypatch.setattr(notice_carry, "judge", _refusing(WORDS, code, status))
    monkeypatch.setattr(notice_take, "check", _refusing(WORDS, code, status))
    assert _end_the_wait_with_words(machines, blocker).status_code == 200
    assert wait_for(lambda: machines.typed) and wait_for(lambda: not _owed(machines))
    (_, text), = machines.typed
    assert WORDS not in text and 'kind="unblocked"' in text and _carried_calls(machines) == ["POST", "GET"]


def test_words_the_sending_machine_did_not_send_are_not_typed(machines):
    _, blocker = _row_waiting_written_by_the_company_tab(machines)
    machines.state["down"] = urllib.error.URLError("no route")
    assert _end_the_wait_with_words(machines, blocker).status_code == 200
    assert wait_for(lambda: not notice_sender._tasks)
    machines.state["down"] = None
    (owed,) = _owed(machines)
    body = {"book": "personal", "notice": owed.id, "kind": owed.notice.kind.value, "item": owed.notice.item_id, "detail": owed.notice.detail,
            "tab": None, "tier": owed.notice.to, "closed": [{"item_id": blocker, "done": True, "words": "words nobody kept", "cut": False}]}
    answer = machines.other.post(notice_carry.PEER_NOTICE_PATH, json=body)
    assert answer.status_code == 403 and answer.json()["detail"]["code"] == "deck_notice_unverified" and machines.typed == []
    assert machines.other.post(notice_carry.PEER_NOTICE_PATH, json={**body, "closed": [{"item_id": "1"}]}).status_code == 400


# A tier no tab of this machine works in and whose folder is not here.
GONE_TIER_ID = f"{AGENT}:tiers/AP/tiers/Gone"
UNREACHED = "届け先のタブがこの機械に無い"


def _company_book(env):
    declaration = next(book for book in read_declarations().books if book.name == "company")
    return open_books.database_of(declaration)


def _company_row(env) -> int:
    """A task of the book with a boundary, held by the Company tier. → its id."""
    project = holding_project(env, "ses_company", "company")
    made = env.client.post("/deck/items", json={"tab": "ses_company", "book": "company", "fields": {
        **ESTIMATES, "level": "task", "no_depends": True, "parent_id": project, "title": "Behind the boundary", "assignee": "me",
        "done_condition": "it works", "start_planned": "2099-12-01", "due": "2099-12-20"}})
    assert made.status_code == 200, made.json()
    return made.json()["item"]["id"]


def _owe(env, kind: str, to: str, row: int, *, starts: bool = False):
    notice = notice_sender.Notice(notice_sender.NoticeKind(kind), to, row)
    (kept,) = pending_notice_service.keep_notices(_company_book(env), [run_state.with_start_mark(notice) if starts else notice])
    return kept


def _said_unreached(env, row: int) -> list[str]:
    return [event.payload["why"] for event in read_service.events_of(_company_book(env), row) if "notice_unreached" in event.payload]


@pytest.mark.parametrize("kind, to, starts", [
    ("unblocked", GONE_TIER_ID, True),
    ("unblocked", GONE_TIER_ID, False),
    ("unblocked", f"company:{GONE_TIER_ID}", False),
    ("answered", "company:ses_elsewhere", False),
    ("answered", "ses_closed_here", False),
], ids=["a start of the run", "a tier not here", "a tier written with the other machine", "a tab of the other machine", "a closed tab of nobody here"])
def test_a_notice_of_a_book_with_a_boundary_with_no_place_on_this_machine_is_finished_at_once_and_the_other_machine_is_never_called(machines, kind, to, starts):
    row = _company_row(machines)
    if to == "ses_closed_here":
        del machines.tabs["ses_company"]
    _owe(machines, kind, to, row, starts=starts)
    assert asyncio.run(notice_sender.resend_owed()) == 0
    assert machines.state["calls"] == [] and machines.typed == [] and pending_notice_service.owed_notices(_company_book(machines)) == []
    assert _said_unreached(machines, row) == [UNREACHED]
    assert asyncio.run(notice_sender.resend_owed()) == 0 and _said_unreached(machines, row) == [UNREACHED]


def test_a_notice_of_a_book_with_a_boundary_waiting_out_a_refusal_is_finished_in_one_pass(machines):
    row = _company_row(machines)
    kept = _owe(machines, "unblocked", f"company:{GONE_TIER_ID}", row)
    pending_notice_service.count_failed_try(_company_book(machines), kept.id)
    assert asyncio.run(notice_sender.resend_owed()) == 0
    assert pending_notice_service.owed_notices(_company_book(machines)) == [] and _said_unreached(machines, row) == [UNREACHED]


def test_a_notice_of_a_book_with_a_boundary_is_typed_into_the_tab_of_the_tier_that_is_here(machines):
    row = _company_row(machines)
    _owe(machines, "unblocked", f"company:{COMPANY_TIER_ID}", row, starts=True)
    assert asyncio.run(notice_sender.resend_owed()) == 1
    assert [tab for tab, _ in machines.typed] == ["ses_company"] and machines.state["calls"] == [] and _said_unreached(machines, row) == []


def test_a_notice_of_a_book_with_a_boundary_for_a_tier_that_is_here_with_no_tab_stays_owed(machines, monkeypatch):
    folder = agent_tree(machines, monkeypatch)
    monkeypatch.setattr(notice_sender, "tier_agents", lambda: {AGENT: {"cwd": str(folder)}})
    row = _company_row(machines)
    _owe(machines, "unblocked", f"{AGENT}:{PLACE_TIER}", row)
    assert asyncio.run(notice_sender.resend_owed()) == 0
    assert machines.state["calls"] == [] and [owed.attempts for owed in pending_notice_service.owed_notices(_company_book(machines))] == [0]
    assert _said_unreached(machines, row) == []


def test_the_tier_that_holds_the_row_sees_in_mine_that_a_notice_had_no_place_and_the_asker_reads_it_in_the_digest_once(machines):
    row = _company_row(machines)
    _owe(machines, "unblocked", GONE_TIER_ID, row)
    asyncio.run(notice_sender.resend_owed())
    mine = machines.client.get("/deck/mine", params={"tab": "ses_company"}).json()
    assert [(one["book"], one["id"], one["kind"]) for one in mine["unreached"]] == [("company", row, "unblocked")]
    assert f"company#{row} (待ちが解けた): {UNREACHED}" in deck_text.waiting_rows_text(mine, "none")
    assert machines.client.get("/deck/mine", params={"tab": "ses_deck"}).json()["unreached"] == []
    database = _company_book(machines)
    days = [f"{(database.today() + timedelta(days=ahead)).isoformat()}T12:00:00+00:00" for ahead in (2, 3)]
    (digest,) = stall_digest_service.make_digests(database, "company", machine_of=lambda writer: None, at=days[0])
    assert digest.notice.to == COMPANY_TIER_ID and "知らせが前の日から届かなかった" in digest.notice.detail and f"#{row}" in digest.notice.detail
    assert "(待ちが解けた)" in digest.notice.detail
    pending_notice_service.mark_delivered(database, digest.id)
    assert stall_digest_service.make_digests(database, "company", machine_of=lambda writer: None, at=days[1]) == []


def test_the_tier_that_asked_for_the_row_sees_in_mine_too_that_a_notice_of_the_boundary_had_no_place(machines):
    project = holding_project(machines, "ses_company", "company")
    asker_tier = "tiers/AP/tiers/Asker"
    (machines.root / "tier-folders" / asker_tier).mkdir(parents=True)
    machines.tabs["ses_asker"] = SessionDef(id="ses_asker", agent_id=AGENT, title="asker", created_at=0, tier=asker_tier)
    made = machines.client.post("/deck/items", json={"tab": "ses_asker", "book": "company", "fields": {
        **ESTIMATES, "level": "task", "no_depends": True, "parent_id": project, "title": "Asked for", "assignee": COMPANY_TIER_ID,
        "done_condition": "it works", "start_planned": "2099-12-01", "due": "2099-12-20"}})
    assert made.status_code == 200, made.json()
    row = made.json()["item"]["id"]
    assert wait_for(lambda: not notice_sender._tasks)
    _owe(machines, "unblocked", GONE_TIER_ID, row)
    asyncio.run(notice_sender.resend_owed())
    # `mine` reads the tab's default book when none is named, so the asker, which does not work inside the boundary, names it
    seen = {tab: machines.client.get("/deck/mine", params={"tab": tab, "book": "company"}).json()["unreached"] for tab in ("ses_asker", "ses_company")}
    assert {tab: [(one["id"], one["kind"]) for one in found] for tab, found in seen.items()} == {"ses_asker": [(row, "unblocked")], "ses_company": [(row, "unblocked")]}


NOT_ALLOWED = (403, {"detail": {"code": "agent_message_peer_not_allowed", "message": "no"}})
REFUSED_WORDS = "届け先のタブの口座が、この機械と連絡できない設定"


def _lines_of_no_place(env, row: int) -> list[str]:
    return [event.payload["why"] for event in read_service.events_of(_book(env)[1], row) if "notice_unreached" in event.payload]


def test_a_notice_the_other_machine_will_never_take_is_finished_after_one_call_and_its_row_says_why(machines):
    task, _ = _question_of_the_company_tab(machines)
    machines.state["answer"] = NOT_ALLOWED
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: not notice_sender._tasks)
    assert _owed(machines) == [] and _carried_calls(machines) == ["POST"] and _lines_of_no_place(machines, task) == [REFUSED_WORDS]
    assert asyncio.run(notice_sender.resend_owed()) == 0 and _carried_calls(machines) == ["POST"]


def test_a_notice_refused_before_and_still_owed_is_finished_at_its_next_try(machines):
    task, remote = _question_of_the_company_tab(machines)
    database = _book(machines)[1]
    (kept,) = pending_notice_service.keep_notices(database, [notice_sender.Notice(notice_sender.NoticeKind.ANSWERED, remote, task)])
    pending_notice_service.count_failed_try(database, kept.id)
    age_last_tries()
    machines.state["answer"] = NOT_ALLOWED
    assert asyncio.run(notice_sender.resend_owed()) == 0
    assert _owed(machines) == [] and _carried_calls(machines) == ["POST"]


@pytest.mark.parametrize("status, code", [(503, "agent_message_check_failed"), (403, "deck_notice_unverified"), (500, "boom")])
def test_a_refusal_that_may_pass_later_is_still_tried_again(machines, status, code):
    task, _ = _question_of_the_company_tab(machines)
    machines.state["answer"] = (status, {"detail": {"code": code, "message": "no"}})
    assert _answer(machines, task).status_code == 200
    assert wait_for(lambda: not notice_sender._tasks)
    age_last_tries()
    assert asyncio.run(notice_sender.resend_owed()) == 0
    assert [owed.attempts for owed in _owed(machines)] == [2] and _lines_of_no_place(machines, task) == []


def test_a_start_the_other_machine_will_never_take_is_shown_in_mine_on_each_row_it_names(machines):
    waiting, _ = _row_waiting_written_by_the_company_tab(machines)
    assert wait_for(lambda: not notice_sender._tasks)
    machines.state["answer"] = NOT_ALLOWED
    database = _book(machines)[1]
    pending_notice_service.keep_notices(database, [notice_sender.Notice(notice_sender.NoticeKind.RUN_START, CLIENT_TIER_ID, waiting, str(waiting))])
    assert asyncio.run(notice_sender.resend_owed()) == 0
    assert _owed(machines) == [] and _lines_of_no_place(machines, waiting) == [REFUSED_WORDS]
    seen = machines.client.get("/deck/mine", params={"tab": "ses_client"}).json()["unreached"]
    assert [(one["id"], one["kind"], one["why"]) for one in seen] == [(waiting, "run_start", REFUSED_WORDS)]


def test_an_entry_a_company_tab_writes_on_a_row_it_does_not_hold_is_told_to_the_holder_here_and_not_carried_back(machines):
    ids = make_tree(machines)
    remote = _company_tab(machines, "ses_client")
    said = machines.client.post(f"/deck/items/personal/{ids['task']}/log", json={"tab": remote, "what": "read on the other machine"})
    assert said.status_code == 200, said.text
    _forget(machines, remote)
    assert wait_for(lambda: machines.typed) and wait_for(lambda: not _owed(machines))
    (tab, text), = machines.typed
    assert tab == "ses_deck" and 'kind="logged"' in text and CLIENT_TIER_ID in text and "read on the other machine" in text
    assert machines.state["calls"] == []


def test_an_entry_for_a_holder_on_a_machine_that_does_not_know_the_kind_yet_stays_owed_and_is_typed_once_it_does(machines):
    waiting, _ = _row_waiting_written_by_the_company_tab(machines)
    machines.state["answer"] = (400, {"detail": {"code": "deck_notice_bad"}})
    said = machines.client.post(f"/deck/items/personal/{waiting}/log", json={"tab": "ses_deck", "what": "the value is 12"})
    assert said.status_code == 200, said.text
    assert wait_for(lambda: not notice_sender._tasks) and machines.typed == []
    assert [(owed.notice.kind.value, owed.attempts) for owed in _owed(machines)] == [("logged", 1)]
    machines.state["answer"] = None
    age_last_tries()
    assert asyncio.run(notice_sender.resend_owed()) == 1 and _owed(machines) == []
    (tab, text), = machines.typed
    assert tab == "ses_client" and 'kind="logged"' in text and "> the value is 12" in text
