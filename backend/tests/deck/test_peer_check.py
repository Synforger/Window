"""`peer_has_commit`: a task of a tier or of the operator that Deck closes once another machine says its running version contains a commit. Which rows may carry it and
who puts it on, which rows the look closes and whom it tells (over a book in memory), then the doors: what a write is refused for, one question for each check of a
look, one notice for a row however often the look runs, and the door that answers the other machine alone. The other machine is replaced by a function."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import pytest

from backend._common import paths
from backend.deck.doors import check_door, commit_probe, notice_sender, peer_commit
from backend.deck.refused import Refused
from backend.deck.rules.done_check_rules import DoneCheck, Verdict
from backend.deck.sample.ticking_clock import TickingClock
from backend.deck.service import check_service, item_service, link_service, read_service, question_service
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.deck.vocabulary import LinkKind, NoticeKind, State
from backend.peers.peer_call import PeerReply
from backend.tests.deck.builders import ESTIMATES, HUMAN, build_tree, operator_task, tab, task, asked_form
from backend.tests.deck.deck_env import TAILNET_CLIENT, deck_env, make_tree  # noqa: F401
from backend.tests.remote_run.samples import GIT_TEST_TIMEOUT_SEC, REPO_NAME, Platform, _seed, platform  # noqa: F401

ALPHA_TIER, BETA_TIER = "agent_a:tiers/alpha", "agent_a:tiers/beta"
ALPHA, BETA = tab(ALPHA_TIER, "tab-alpha"), tab(BETA_TIER, "tab-beta")
CHECK = f"peer_has_commit home {REPO_NAME} abc1234"


@pytest.fixture
def database() -> Iterator[DeckDatabase]:
    with DeckDatabase.open(MEMORY_PATH, clock=TickingClock(datetime(2026, 12, 20, 3, 0, tzinfo=timezone.utc))) as opened:
        yield opened


def met(check: DoneCheck) -> Verdict:
    return Verdict(True, "home has it")


def held_by_a_tier(database: DeckDatabase, ids: dict, **fields) -> int:
    values = {"assignee": ALPHA_TIER, "done_check": CHECK, **ESTIMATES, **fields}
    return item_service.create_item(database, ALPHA, task(parent_id=ids["project"], **values)).id or 0


def row(database: DeckDatabase, item_id: int):
    found = read_service.get_item(database, item_id)
    assert found is not None
    return found


def test_a_task_of_a_tier_is_closed_with_no_actuals_its_wait_emptied_and_its_tier_told(database: DeckDatabase) -> None:
    ids = build_tree(database)
    item = held_by_a_tier(database, ids, state=State.WAITING, waiting_on="the other machine", wait_condition="deployed", next_check="2026-12-22")
    (told,) = check_service.close_met_tasks(database, met)
    closed = row(database, item)
    assert (closed.state, closed.waiting_on, closed.wait_condition, closed.next_check, closed.actual_hours) == (State.DONE, None, None, None, None)
    assert closed.done_evidence.startswith(f"機械の確かめ `{CHECK}` (") and closed.done_evidence.endswith("): home has it")
    assert told.creator is None
    assert [(notice.kind, notice.to, notice.item_id, notice.detail) for notice in told.others] == [(NoticeKind.CHECKED, ALPHA_TIER, item, closed.done_evidence)]


@pytest.mark.parametrize("holder, kinds", [(ALPHA_TIER, [NoticeKind.UNBLOCKED]), (BETA_TIER, [NoticeKind.CHECKED, NoticeKind.UNBLOCKED])])
def test_a_tier_told_that_a_row_may_go_on_is_told_that_alone(database: DeckDatabase, holder: str, kinds: list[NoticeKind]) -> None:
    ids = build_tree(database)
    item = held_by_a_tier(database, ids)
    later = held_by_a_tier(database, ids, assignee=holder, done_check=None, title="later")
    link_service.add_link(database, HUMAN, later, LinkKind.DEPENDS, item)
    (told,) = check_service.close_met_tasks(database, met)
    assert [notice.kind for notice in told.others] == kinds


def test_a_row_that_needs_another_open_row_waits_for_an_answer_or_needs_a_human_stays_and_nothing_is_asked(database: DeckDatabase) -> None:
    ids = build_tree(database)
    first = held_by_a_tier(database, ids, done_check=None, title="first")
    behind = held_by_a_tier(database, ids, title="behind")
    link_service.add_link(database, HUMAN, behind, LinkKind.DEPENDS, first)
    asked = held_by_a_tier(database, ids, title="asked")
    question_service.ask_item(database, ALPHA, asked, question="Which one?", recommendation="A", candidates=["A"], due="2026-12-24", **asked_form(["A"]))
    held_by_a_tier(database, ids, title="human", needs_human=True)
    assert check_service.peer_questions(database) == set()
    assert check_service.close_met_tasks(database, met) == []


def test_a_line_to_another_deck_file_does_not_keep_the_check_from_closing_the_row(database: DeckDatabase) -> None:
    ids = build_tree(database)
    item = held_by_a_tier(database, ids)
    link_service.add_link(database, HUMAN, item, LinkKind.DEPENDS, external_db="other.sqlite")
    assert len(check_service.close_met_tasks(database, met)) == 1


def test_each_question_is_listed_once(database: DeckDatabase) -> None:
    ids = build_tree(database)
    held_by_a_tier(database, ids)
    held_by_a_tier(database, ids, title="the same question")
    assert check_service.peer_questions(database) == {DoneCheck("peer_has_commit", ("home", REPO_NAME, "abc1234"))}


def test_a_row_opened_again_is_not_closed_twice_by_one_check_and_is_looked_at_once_the_check_is_written_anew(database: DeckDatabase) -> None:
    ids = build_tree(database)
    item = held_by_a_tier(database, ids)
    assert len(check_service.close_met_tasks(database, met)) == 1
    item_service.move_state(database, ALPHA, item, State.DOING)
    assert check_service.close_met_tasks(database, met) == [] and row(database, item).state is State.DOING
    item_service.update_item(database, ALPHA, item, {"done_check": f"peer_has_commit home {REPO_NAME} def5678"})
    assert len(check_service.close_met_tasks(database, met)) == 1


def test_only_the_tier_that_holds_a_task_or_the_operators_words_put_the_check_on_it(database: DeckDatabase) -> None:
    ids = build_tree(database)
    item = held_by_a_tier(database, ids, done_check=None)
    with pytest.raises(Refused) as changed:
        item_service.update_item(database, BETA, item, {"done_check": CHECK})
    with pytest.raises(Refused) as made:
        item_service.create_item(database, BETA, task(parent_id=ids["project"], assignee=ALPHA_TIER, done_check=CHECK, **ESTIMATES))
    assert changed.value.codes == made.value.codes == ["not_the_closer:task"]
    assert item_service.update_item(database, BETA.with_operator_said("close it when it is there"), item, {"done_check": CHECK}).item.done_check == CHECK
    assert item_service.update_item(database, BETA, item, {"title": "renamed"}).item.title == "renamed"


@pytest.mark.parametrize("line", ["vm_stopped Windows11", "port_closed 8443", "process_gone /tmp/vm.pid", "branch_gone /srv/repo feature/x"])
def test_the_kinds_that_look_at_this_machine_stay_for_the_operators_tasks(database: DeckDatabase, line: str) -> None:
    ids = build_tree(database)
    item = held_by_a_tier(database, ids, done_check=None)
    with pytest.raises(Refused) as caught:
        item_service.update_item(database, ALPHA, item, {"done_check": line})
    assert caught.value.codes == ["invalid_check:operator_task_only"]


def test_the_operators_task_takes_the_check_and_its_maker_is_told(database: DeckDatabase) -> None:
    ids = build_tree(database)
    item = item_service.create_item(database, ALPHA, operator_task(parent_id=ids["project"], done_check=CHECK)).id or 0
    (told,) = check_service.close_met_tasks(database, met)
    assert row(database, item).state is State.DONE and told.creator is not None and told.creator.tab == "tab-alpha"


def test_a_row_a_person_holds_takes_no_check(database: DeckDatabase) -> None:
    ids = build_tree(database)
    with pytest.raises(Refused) as caught:
        item_service.create_item(database, ALPHA.with_operator_said("Someone checks it"), task(parent_id=ids["project"], assignee="Someone", done_check=CHECK, **ESTIMATES))
    assert caught.value.codes == ["invalid_check:tier_or_operator_task_only"]


# --- the doors ---


@pytest.fixture
def machines(deck_env, platform: Platform, monkeypatch):  # noqa: F811
    """`deck_env` with one other machine called `home` and a platform root whose list names `proj`; `asked` holds what that machine was asked and `answer` what it says."""
    deck_env.guard.configure(agent_message_peers={"home": {"url": "https://home.test", "address": TAILNET_CLIENT[0]}})
    asked: list[dict] = []
    answer = {"status": 200, "body": {"ok": True, "repo_known": True, "has": True, "at": "abc1234abc1234"}}

    async def call(name, peer, path, payload=None, timeout=0.0):
        asked.append({"machine": name, "path": path, **payload})
        return PeerReply(answer["status"], answer["body"], connected=True)

    monkeypatch.setattr(peer_commit, "call_peer", call)
    deck_env.asked, deck_env.answer, deck_env.head = asked, answer, platform.head
    return deck_env


def _made(env, ids: dict, **fields):
    body = {"level": "task", "no_depends": True, "parent_id": ids["project"], "title": "See it there", "assignee": "me", "done_condition": "it runs there",
            "start_planned": "2099-12-01", "due": "2099-12-10", **ESTIMATES, **fields}
    return env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "fields": body})


def _look() -> int:
    async def run() -> int:
        seen = await check_door.look_in_books()
        await asyncio.gather(*list(notice_sender._tasks))
        return seen

    return asyncio.run(run())


def _told(env) -> list[str]:
    return [text for _, text in env.typed if 'kind="checked"' in text]


@pytest.mark.timeout(GIT_TEST_TIMEOUT_SEC)
@pytest.mark.parametrize("line, code", [
    ("peer_has_commit elsewhere proj {head}", "invalid_check:unknown_machine"),
    ("peer_has_commit home private-notes {head}", "invalid_check:unknown_repo"),
    ("peer_has_commit home proj 0000000", "invalid_check:commit_not_on_branch"),
    ("peer_has_commit home proj main", "invalid_check:argument_form"),
])
def test_a_check_that_could_never_hold_is_refused_when_it_is_written(machines, line: str, code: str) -> None:
    ids = make_tree(machines)
    refused = _made(machines, ids, done_check=line.format(head=machines.head))
    assert refused.status_code == 400 and code in refused.text, refused.text
    item = _made(machines, ids).json()["item"]["id"]
    for door, body in ((machines.client, {"tab": "ses_deck", "changes": {"done_check": line.format(head=machines.head)}}),):
        changed = door.patch(f"/deck/items/personal/{item}", json=body)
        assert changed.status_code == 400 and code in changed.text, changed.text


@pytest.mark.timeout(GIT_TEST_TIMEOUT_SEC)
def test_one_question_is_asked_once_a_look_and_a_closed_row_is_told_of_once(machines) -> None:
    ids = make_tree(machines)
    line = f"peer_has_commit home proj {machines.head}"
    rows = [_made(machines, ids, done_check=line, title=f"See it there {number}") for number in (1, 2)]
    assert [made.status_code for made in rows] == [200, 200], rows[0].text
    machines.answer.update(status=None, body={})
    assert _look() == 0 and len(machines.asked) == 1 and _told(machines) == []
    machines.answer.update(status=200, body={"ok": True, "repo_known": True, "has": True, "at": "abc1234abc1234"})
    assert _look() == 2
    assert machines.asked[-1] == {"machine": "home", "path": "/agent-messages/deck/has-commit", "repo": "proj", "commit": machines.head}
    assert len(_told(machines)) == 2 and all("確かめが当たったので機械が済にしました" in text for text in _told(machines))
    assert _look() == 0 and len(machines.asked) == 2 and len(_told(machines)) == 2


@pytest.mark.timeout(GIT_TEST_TIMEOUT_SEC)
def test_the_door_answers_the_configured_machine_alone_and_says_nothing_of_a_repository_off_the_list(machines) -> None:
    question = {"repo": "proj", "commit": machines.head}
    assert machines.client.post(peer_commit.PEER_HAS_COMMIT_PATH, json=question).status_code == 403
    assert machines.public.post(peer_commit.PEER_HAS_COMMIT_PATH, json=question).status_code == 403
    assert machines.screen.post(peer_commit.PEER_HAS_COMMIT_PATH, json=question).json() == {"ok": True, "repo_known": True, "has": True, "at": machines.head}
    assert machines.screen.post(peer_commit.PEER_HAS_COMMIT_PATH, json={**question, "repo": "private-notes"}).json() == {"ok": True, "repo_known": False}
    assert machines.screen.post(peer_commit.PEER_HAS_COMMIT_PATH, json={**question, "commit": "--all"}).status_code == 400
