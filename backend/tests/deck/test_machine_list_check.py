"""`peer_has_commit` for a repository of the machine's own list: the name never goes to the other machine as it is, the check is written only when that machine says it
lists it too, and the machine that is asked finds it by a hash in either of its lists and writes nothing down for a hash that fits none."""
from __future__ import annotations

import asyncio
import json
import logging

import pytest

from backend.deck.doors import check_door, notice_sender, peer_commit
from backend.deck.rules.peer_commit_rules import name_hash, name_of_hash
from backend.peers.peer_call import PeerReply
from backend.tests.deck.builders import ESTIMATES
from backend.tests.deck.deck_env import TAILNET_CLIENT, deck_env, make_tree  # noqa: F401
from backend.tests.remote_run.samples import CLONE_PATH, GIT_TEST_TIMEOUT_SEC, REPO_NAME, Platform, _seed, platform  # noqa: F401

pytestmark = pytest.mark.timeout(GIT_TEST_TIMEOUT_SEC)

OWN_NAME, THEIR_NAME = "own-notes", "their-notes"
HAS_IT = {"ok": True, "repo_known": True, "has": True, "at": "abc1234abc1234"}


def write_own_list(platform: Platform, name: str = OWN_NAME) -> None:  # noqa: F811
    folder = platform.root / "config" / "platform"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "repos.toml").write_text(f'[[repo]]\nname = "{name}"\npath = "{CLONE_PATH}"\n', encoding="utf-8")


@pytest.fixture
def machines(deck_env, platform: Platform, monkeypatch):  # noqa: F811
    """`deck_env` with one other machine called `home`; `asked` holds every body sent to it and `answer` what it says. This machine's own list names `own-notes`."""
    deck_env.guard.configure(agent_message_peers={"home": {"url": "https://home.test", "address": TAILNET_CLIENT[0]}})
    write_own_list(platform)
    asked: list[dict] = []
    answer: dict = {"status": 200, "body": HAS_IT}

    async def call(name, peer, path, payload=None, timeout=0.0):
        asked.append(payload)
        return PeerReply(answer["status"], answer["body"], connected=answer["status"] is not None)

    monkeypatch.setattr(peer_commit, "call_peer", call)
    deck_env.asked, deck_env.answer, deck_env.head = asked, answer, platform.head
    return deck_env


def made(env, ids: dict, line: str, title: str = "See it there"):
    fields = {"level": "task", "no_depends": True, "parent_id": ids["project"], "title": title, "assignee": "me", "done_condition": "it runs there",
              "start_planned": "2099-12-01", "due": "2099-12-10", "done_check": line, **ESTIMATES}
    return env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "fields": fields})


def titles(env) -> list[str]:
    return [row["title"] for row in env.client.get("/deck/items", params={"tab": "ses_deck", "book": "personal"}).json()["items"]]


def look() -> int:
    async def run() -> int:
        seen = await check_door.look_in_books()
        await asyncio.gather(*list(notice_sender._tasks))
        return seen

    return asyncio.run(run())


def test_a_name_of_the_own_list_goes_out_as_a_hash_made_anew_for_each_question(machines) -> None:
    ids = make_tree(machines)
    written = made(machines, ids, f"peer_has_commit home {OWN_NAME} {machines.head}")
    assert written.status_code == 200, written.text
    assert look() == 1
    assert len(machines.asked) == 2 and OWN_NAME not in json.dumps(machines.asked)
    for question in machines.asked:
        assert set(question) == {"nonce", "repo_hash", "commit"} and question["commit"] == machines.head
        assert len(bytes.fromhex(question["nonce"])) >= 16
        assert name_of_hash([REPO_NAME, OWN_NAME], question["nonce"], question["repo_hash"]) == OWN_NAME
    assert len({question["nonce"] for question in machines.asked}) == len({question["repo_hash"] for question in machines.asked}) == 2


def test_a_name_of_the_shared_list_goes_as_it_is_and_nothing_is_asked_when_it_is_written(machines) -> None:
    ids = make_tree(machines)
    assert made(machines, ids, f"peer_has_commit home {REPO_NAME} {machines.head}").status_code == 200
    assert machines.asked == []
    assert look() == 1 and machines.asked == [{"repo": REPO_NAME, "commit": machines.head}]


@pytest.mark.parametrize("status, body, code", [
    (200, {"ok": True, "repo_known": False}, "invalid_check:unknown_repo"),
    (None, {}, "invalid_check:peer_not_answering"),
    (400, {"detail": {"code": "deck_has_commit_invalid"}}, "invalid_check:peer_not_answering"),
    (404, {"detail": "Not Found"}, "invalid_check:peer_not_answering"),
    (200, {"ok": True}, "invalid_check:peer_not_answering"),
    (200, {"ok": True, "repo_known": "yes"}, "invalid_check:peer_not_answering"),
    (200, {"ok": False, "repo_known": True}, "invalid_check:peer_not_answering"),
])
def test_a_check_the_other_machine_does_not_say_it_can_answer_is_not_written(machines, status: int | None, body: dict, code: str) -> None:
    ids = make_tree(machines)
    machines.answer.update(status=status, body=body)
    before = titles(machines)
    refused = made(machines, ids, f"peer_has_commit home {OWN_NAME} {machines.head}")
    assert refused.status_code == 400 and code in refused.text, refused.text
    assert REPO_NAME not in refused.text and titles(machines) == before
    assert len(machines.asked) == 1 and OWN_NAME not in json.dumps(machines.asked)


@pytest.mark.parametrize("line, code", [
    (f"peer_has_commit home {THEIR_NAME} {{head}}", "invalid_check:unknown_repo"),
    (f"peer_has_commit home {OWN_NAME} 0000000", "invalid_check:commit_not_on_branch"),
    (f"peer_has_commit elsewhere {OWN_NAME} {{head}}", "invalid_check:unknown_machine"),
])
def test_a_check_this_machine_refuses_itself_asks_nothing(machines, caplog, line: str, code: str) -> None:
    ids = make_tree(machines)
    refused = made(machines, ids, line.format(head=machines.head))
    assert refused.status_code == 400 and code in refused.text, refused.text
    assert machines.asked == [] and THEIR_NAME not in refused.text + caplog.text


def test_the_asked_machine_finds_a_hashed_name_in_either_list_and_a_named_one_in_the_shared_list_alone(machines) -> None:
    def asked(**question) -> dict:
        return machines.screen.post(peer_commit.PEER_HAS_COMMIT_PATH, json={"commit": machines.head, **question}).json()

    nonce = "0f" * 16
    found = {"ok": True, "repo_known": True, "has": True, "at": machines.head}
    for name in (OWN_NAME, REPO_NAME):
        assert asked(nonce=nonce, repo_hash=name_hash(nonce, name)) == found
    assert asked(repo=REPO_NAME) == found
    assert asked(repo=OWN_NAME) == {"ok": True, "repo_known": False}


def test_a_hash_that_fits_no_name_is_answered_as_an_unlisted_name_and_nothing_is_logged(machines, caplog) -> None:
    nonce = "0f" * 16
    question = {"nonce": nonce, "repo_hash": name_hash(nonce, THEIR_NAME), "commit": machines.head}
    with caplog.at_level(logging.DEBUG, logger="backend"):
        answer = machines.screen.post(peer_commit.PEER_HAS_COMMIT_PATH, json=question)
    assert answer.json() == {"ok": True, "repo_known": False}
    assert [record for record in caplog.records if record.name.startswith("backend")] == []


@pytest.mark.parametrize("question", [
    {"nonce": "0f" * 15, "repo_hash": "a" * 64},
    {"nonce": "0f" * 16, "repo_hash": "a" * 63},
    {"nonce": "0f" * 16},
    {},
])
def test_a_question_that_names_no_repository_in_either_form_is_400(machines, question: dict) -> None:
    answer = machines.screen.post(peer_commit.PEER_HAS_COMMIT_PATH, json={"commit": machines.head, **question})
    assert answer.status_code == 400 and answer.json()["detail"]["code"] == "deck_has_commit_invalid"
