"""What a machine answers about the version of a shared repository that runs on it, over real git repositories: a clone at its head, the backend's own clone at the
commit its process started at (and a newer commit that needs no restart), a commit it does not know, a repository the shared list does not name, and whether a commit
is on the branch the running copy follows."""
from __future__ import annotations

from pathlib import Path

import pytest

from backend.deck.doors import commit_probe
from backend.deck.rules.done_check_rules import DoneCheck
from backend.deck.rules.peer_commit_rules import judge_answer
from backend.remote_run.repo_list import listed_repos
from backend.tests.remote_run.samples import CLONE_PATH, GIT_TEST_TIMEOUT_SEC, REPO_NAME, Platform, git, platform, _seed  # noqa: F401

pytestmark = pytest.mark.timeout(GIT_TEST_TIMEOUT_SEC)

ELSEWHERE = Path("/nowhere/code.py")
ROW = f"""[[repo]]
name = "{REPO_NAME}"
path = "{CLONE_PATH}"
branch = "main"
restart_on = ["backend/", "pyproject.toml"]
restart_ignore = ["backend/tests/"]
"""


@pytest.fixture
def listed(platform: Platform) -> Platform:  # noqa: F811
    (platform.root / "manifest" / "repos.toml").write_text(ROW, encoding="utf-8")
    return platform


@pytest.fixture(autouse=True)
def nothing_started(monkeypatch) -> None:
    monkeypatch.setattr(commit_probe, "_started_commit", None)


def pulled(platform: Platform, files: dict[str, str]) -> str:  # noqa: F811
    """Commit `files`, push them and bring the clone to them, as a deploy does."""
    head = platform.push(files)
    git(platform.clone, "pull", "-q", "--ff-only", "origin", "main")
    return head


def test_a_clone_that_holds_the_code_of_no_backend_runs_its_head(listed: Platform) -> None:
    first = listed.head
    later = listed.push({"a.txt": "a\n"})
    before = commit_probe.answer(REPO_NAME, later, code=ELSEWHERE)
    assert before == {"repo_known": True, "has": False, "at": first}
    git(listed.clone, "pull", "-q", "--ff-only", "origin", "main")
    assert commit_probe.answer(REPO_NAME, later[:7], code=ELSEWHERE) == {"repo_known": True, "has": True, "at": later}
    assert commit_probe.answer(REPO_NAME, first, code=ELSEWHERE)["has"] is True
    assert commit_probe.answer(REPO_NAME, "0" * 40, code=ELSEWHERE) == {"repo_known": True, "has": False, "at": later}


def test_the_backends_own_clone_runs_the_commit_its_process_started_at_until_a_restart(listed: Platform) -> None:
    code = listed.clone / "backend" / "deck.py"
    started = pulled(listed, {"backend/deck.py": "one\n"})
    commit_probe.keep_started_commit(code=code)
    moved = pulled(listed, {"backend/deck.py": "two\n"})
    assert commit_probe.answer(REPO_NAME, moved, code=code) == {"repo_known": True, "has": False, "at": started}
    commit_probe.keep_started_commit(code=code)
    assert commit_probe.answer(REPO_NAME, moved, code=code) == {"repo_known": True, "has": True, "at": moved}


def test_a_newer_commit_that_needs_no_restart_counts_once_the_clone_is_at_it(listed: Platform) -> None:
    code = listed.clone / "backend" / "deck.py"
    started = pulled(listed, {"backend/deck.py": "one\n"})
    commit_probe.keep_started_commit(code=code)
    screen = listed.push({"frontend/a.js": "a\n", "backend/tests/test_a.py": "a\n", "docs/a.md": "a\n"})
    assert commit_probe.answer(REPO_NAME, screen, code=code)["has"] is False  # pushed, not pulled
    git(listed.clone, "pull", "-q", "--ff-only", "origin", "main")
    found = commit_probe.answer(REPO_NAME, screen, code=code)
    assert found == {"repo_known": True, "has": True, "at": started, "clone_at": screen}
    said = judge_answer(DoneCheck("peer_has_commit", ("home", REPO_NAME, screen[:7])), 200, {"ok": True, **found}).detail
    assert said.startswith(f"home に置いてある版は {screen[:12]} で、 {screen[:7]} を含む") and started[:12] in said
    needs = pulled(listed, {"pyproject.toml": "x\n"})
    assert commit_probe.answer(REPO_NAME, needs, code=code)["has"] is False
    assert commit_probe.answer(REPO_NAME, screen, code=code)["has"] is True


def test_a_process_whose_start_commit_is_unknown_says_it_has_nothing(listed: Platform) -> None:
    code = listed.clone / "backend" / "deck.py"
    assert commit_probe.answer(REPO_NAME, listed.head, code=code) == {"repo_known": True, "has": False, "at": None}


def test_a_repository_the_shared_list_does_not_name_is_answered_with_nothing_else(listed: Platform) -> None:
    assert commit_probe.answer("private-notes", listed.head, code=ELSEWHERE) == {"repo_known": False}


def test_only_a_commit_on_the_followed_branch_of_this_clone_is_on_it(listed: Platform) -> None:
    row = listed_repos()[REPO_NAME]
    assert commit_probe.on_followed_branch(row, listed.head)
    git(listed.pusher, "checkout", "-q", "-b", "side")
    (listed.pusher / "side.txt").write_text("side\n", encoding="utf-8")
    git(listed.pusher, "add", "-A")
    git(listed.pusher, "commit", "-q", "-m", "side")
    git(listed.pusher, "push", "-q", "origin", "side")
    side = git(listed.pusher, "rev-parse", "HEAD")
    git(listed.clone, "fetch", "-q", "origin")
    assert not commit_probe.on_followed_branch(row, side)
    assert not commit_probe.on_followed_branch(row, "0" * 40)


@pytest.mark.parametrize("status, body, met", [
    (None, {}, False),
    (404, {"detail": "Not Found"}, False),
    (403, {}, False),
    (200, {"ok": True, "repo_known": False}, False),
    (200, {"ok": True, "repo_known": True, "has": False, "at": "abc1234"}, False),
    (200, {"ok": True, "repo_known": True, "has": "yes", "at": "abc1234"}, False),
    (200, {"ok": True, "repo_known": True, "has": True, "at": "abc1234"}, True),
])
def test_only_an_answer_that_says_the_commit_is_there_meets_the_check(status: int | None, body: dict, met: bool) -> None:
    assert judge_answer(DoneCheck("peer_has_commit", ("home", REPO_NAME, "abc1234")), status, body).met is met
