"""A check in a write of a book the other machine keeps is judged before the body is carried: a repository's name goes there only when the shared list holds it or
that machine has said it lists it, whichever door the write is for."""
from __future__ import annotations

import shutil

import pytest

from backend._common import paths
from backend.deck.doors import peer_commit
from backend.deck.relay.relay_send import RELAY_PATH
from backend.tests.deck.builders import ESTIMATES
from backend.tests.deck.deck_env import deck_env, make_tree  # noqa: F401
from backend.tests.deck.relay.two_machines import machines  # noqa: F401
from backend.tests.remote_run.samples import CLONE_PATH, GIT_TEST_TIMEOUT_SEC, REPO_NAME, Platform, _seed, platform  # noqa: F401

pytestmark = pytest.mark.timeout(GIT_TEST_TIMEOUT_SEC)

OWN_NAME, UNLISTED_NAME = "own-notes", "their-notes"
TAB = {"tab": "ses_deck"}


def own_list(*names: str) -> str:
    return "".join(f'[[repo]]\nname = "{name}"\npath = "{CLONE_PATH}"\n' for name in names)


@pytest.fixture
def listed(machines, platform: Platform, monkeypatch):  # noqa: F811
    """The two machines with one platform root each: `proj` is on the shared list of both, `own-notes` on the company's own list alone until `home_lists_it`."""
    ids = make_tree(machines)
    roots = {"company": platform.root, "home": platform.root.parent / "home-root"}
    (roots["home"] / "manifest").mkdir(parents=True)
    (roots["home"] / "manifest" / "repos.toml").write_text((platform.root / "manifest" / "repos.toml").read_text(), encoding="utf-8")
    for name, root in roots.items():
        (root / "config" / "platform").mkdir(parents=True)
    shutil.copytree(platform.clone, roots["home"] / CLONE_PATH)  # a clone under its own root: one that leaves the root is not listed
    (roots["company"] / "config" / "platform" / "repos.toml").write_text(own_list(OWN_NAME), encoding="utf-8")
    become = machines.machines.become

    def become_with_its_root(name: str) -> None:
        become(name)
        monkeypatch.setattr(paths, "PLATFORM_ROOT", roots[name])

    monkeypatch.setattr(machines.machines, "become", become_with_its_root)
    machines.machines.use("company")
    bodies: list[tuple[str, dict]] = []
    call = machines.machines.call

    def recording(url: str, payload: dict | None, timeout: float):
        bodies.append((url, payload or {}))
        return call(url, payload, timeout)

    monkeypatch.setattr("backend.peers.peer_call._call_peer", recording)
    machines.ids, machines.head, machines.roots, machines.bodies = ids, platform.head, roots, bodies
    return machines


def home_lists_it(env) -> None:
    (env.roots["home"] / "config" / "platform" / "repos.toml").write_text(own_list(OWN_NAME), encoding="utf-8")


def fields_of(env, line: str) -> dict:
    return {"level": "task", "no_depends": True, "parent_id": env.ids["project"], "title": "See it there", "assignee": "me", "done_condition": "it runs there",
            "start_planned": "2099-12-01", "due": "2099-12-10", "done_check": line, **ESTIMATES}


def writes(env, line: str) -> dict:
    """The doors a check comes in by, each as `() -> response`."""
    task = env.ids["task"]
    return {
        "add": lambda: env.client.post("/deck/items", json={**TAB, "book": "personal", "fields": fields_of(env, line)}),
        "set": lambda: env.client.patch(f"/deck/items/personal/{task}", json={**TAB, "changes": {"done_check": line}}),
        "answer": lambda: env.client.post(f"/deck/items/personal/{task}/answer", json={**TAB, "answer": "yes", "operator_does": "Look there", "does_due": "2099-12-09",
                                                                                     "does_done_condition": "seen", "does_check": line}),
        "proposed row": lambda: env.client.post("/deck/proposals/personal/rows", json={**TAB, "fields": fields_of(env, line)}),
        "proposed change": lambda: env.client.post("/deck/proposals/personal/changes", json={**TAB, "item_id": task, "changes": {"done_check": line}}),
        "screen add": lambda: env.screen.post("/deck/operator/items", json={"book": "personal", "fields": fields_of(env, line)}),
        "screen set": lambda: env.screen.patch(f"/deck/operator/items/personal/{task}", json={"changes": {"done_check": line}}),
    }


DOORS = ["add", "set", "answer", "proposed row", "proposed change", "screen add", "screen set"]


def carried(env) -> list[dict]:
    return [body for url, body in env.bodies if url.endswith(RELAY_PATH)]


def questions(env) -> list[dict]:
    return [body for url, body in env.bodies if url.endswith(peer_commit.PEER_HAS_COMMIT_PATH)]


def sent_from_company(env) -> str:
    return str([body for url, body in env.bodies if url.startswith("http://home.test")])


@pytest.mark.parametrize("door", DOORS)
def test_a_name_the_keeper_does_not_list_is_never_carried(listed, door: str) -> None:
    refused = writes(listed, f"peer_has_commit company {OWN_NAME} {listed.head}")[door]()
    assert refused.status_code == 400 and "invalid_check:unknown_repo" in refused.text, refused.text
    assert carried(listed) == [] and len(questions(listed)) == 1 and OWN_NAME not in sent_from_company(listed)


@pytest.mark.parametrize("door", DOORS)
def test_a_name_on_no_list_of_this_machine_is_refused_with_nothing_asked_or_carried(listed, door: str) -> None:
    refused = writes(listed, f"peer_has_commit company {UNLISTED_NAME} {listed.head}")[door]()
    assert refused.status_code == 400 and "invalid_check:unknown_repo" in refused.text, refused.text
    assert listed.bodies == []


@pytest.mark.parametrize("line, code", [
    (f"peer_has_commit company {OWN_NAME}", "invalid_check:argument_count"),
    (f"peer_has_commit company {OWN_NAME} main", "invalid_check:argument_form"),
    (f"peer_has_comit company {OWN_NAME} abc1234", "invalid_check:unknown_kind"),
])
def test_a_line_that_cannot_be_read_is_refused_before_it_is_carried(listed, line: str, code: str) -> None:
    refused = writes(listed, line)["set"]()
    assert refused.status_code == 400 and code in refused.text, refused.text
    assert listed.bodies == []


def test_a_name_the_keeper_lists_too_is_carried_and_written(listed) -> None:
    home_lists_it(listed)
    made = writes(listed, f"peer_has_commit company {OWN_NAME} {listed.head}")["add"]()
    assert made.status_code == 200, made.text
    assert made.json()["item"]["done_check"] == f"peer_has_commit company {OWN_NAME} {listed.head}"
    assert len(carried(listed)) == 1
    assert [set(question) for question in questions(listed)] == [{"nonce", "repo_hash", "commit"}] * 2  # before it goes, and by the keeper as it writes


def test_a_name_of_the_shared_list_and_a_check_of_another_kind_are_carried_with_nothing_asked_first(listed) -> None:
    assert writes(listed, f"peer_has_commit company {REPO_NAME} {listed.head}")["add"]().status_code == 200
    assert len(carried(listed)) == 1 and questions(listed) == []
    writes(listed, "port_closed 8443")["screen set"]()
    assert len(carried(listed)) == 2 and questions(listed) == []
