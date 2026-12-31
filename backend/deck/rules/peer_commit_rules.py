"""The two sides of `peer_has_commit`, pure. The machine that is asked: the git commands it runs over one clone (lists, never a shell line, over local references
only) and whether the version that runs there contains the commit. The machine that asks: what the answer means for the check. Used by `doors/commit_probe.py`
(asked) and `doors/peer_commit.py` (asking).
"""
from __future__ import annotations

from pathlib import Path
from typing import Sequence

from backend.deck.rules.done_check_rules import GIT_SAFE_OPTIONS, DoneCheck, Verdict

# The exit code of a git command that answers yes (`merge-base --is-ancestor`, `diff --quiet` with no difference).
GIT_YES_CODE = 0
# How many characters of a commit a sentence repeats.
COMMIT_SHOWN_CHARS = 12


def git_command(clone: Path, *words: str) -> list[str]:
    """A git command over `clone` that the clone's own configuration cannot make run anything."""
    return ["git", *GIT_SAFE_OPTIONS, "-C", str(clone), *words]


def head_command(folder: Path) -> list[str]:
    """The commit the clone that holds `folder` is at."""
    return git_command(folder, "rev-parse", "--verify", "--quiet", "HEAD")


def resolve_command(clone: Path, commit: str) -> list[str]:
    """The whole name of the commit `commit` names in `clone`."""
    return git_command(clone, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}")


def resolved_commit(commit: str, output: str, exit_code: int | None) -> str | None:
    """The whole name `resolve_command` printed, None when the clone does not know the commit (or the word named a branch or a tag instead)."""
    found = output.strip()
    return found if exit_code == GIT_YES_CODE and found.lower().startswith(commit.lower()) else None


def contains_command(clone: Path, commit: str, running: str) -> list[str]:
    """Exits `GIT_YES_CODE` when `commit` is `running` or an ancestor of it."""
    return git_command(clone, "merge-base", "--is-ancestor", commit, running)


def same_paths_command(clone: Path, running: str, commit: str, paths: Sequence[str], ignored: Sequence[str]) -> list[str]:
    """Exits `GIT_YES_CODE` when `running` and `commit` do not differ in `paths` (the ones a restart follows) apart from `ignored`."""
    return git_command(clone, "diff", "--quiet", "--no-ext-diff", "--no-textconv", running, commit, "--", *paths, *(f":(exclude){path}" for path in ignored))


def judge_answer(check: DoneCheck, status: int | None, body: dict) -> Verdict:
    """What the answer of the other machine means: met only when it says the version that runs there contains the commit. No answer, a version with no such door
    and any other answer are not met."""
    machine, repo, commit = check.arguments
    if status is None:
        return Verdict(False, f"{machine} が答えなかった")
    if status != 200 or body.get("ok") is not True:
        return Verdict(False, f"{machine} が {status} を返した (版が古くて口が無い物も含む)")
    if body.get("repo_known") is not True:
        return Verdict(False, f"{machine} の共有の一覧に {repo} が無い")
    at = body.get("at")
    shown = at[:COMMIT_SHOWN_CHARS] if isinstance(at, str) and at.isalnum() else "(不明)"
    if body.get("has") is not True:
        return Verdict(False, f"{machine} は {shown} で動いていて、 {commit} を含まない")
    return Verdict(True, f"{machine} は {shown} で動いていて、 {commit} を含む")
