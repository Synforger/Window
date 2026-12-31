"""The two sides of `peer_has_commit`, pure. The machine that is asked: the git commands it runs over one clone (lists, never a shell line, over local references
only) and which repository a question that names it by a hash is about. The machine that asks: what the answer means, for the check and for the write of one.
The hash both make: a name that is not on the shared list is never sent as it is. Used by `doors/commit_probe.py` (asked), `doors/peer_commit.py` (asking) and
`routes/deck_peer.py`.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable, Sequence

from backend.deck.rules.done_check_rules import GIT_SAFE_OPTIONS, DoneCheck, Verdict

# The exit code of a git command that answers yes (`merge-base --is-ancestor`, `diff --quiet` with no difference).
GIT_YES_CODE = 0
# How many characters of a commit a sentence repeats.
COMMIT_SHOWN_CHARS = 12
# How many random bytes make the salt of one question that names its repository by a hash.
NONCE_BYTES = 16
# The salt as it is sent (hexadecimal, at least `NONCE_BYTES` of them) and the hash of a name (sha256).
_NONCE_FORM = re.compile(rf"[0-9a-f]{{{NONCE_BYTES * 2},128}}")
_NAME_HASH_FORM = re.compile(r"[0-9a-f]{64}")


def name_hash(nonce: str, name: str) -> str:
    """What stands for the repository `name` in the question salted with `nonce`."""
    return hashlib.sha256(f"{nonce}\n{name}".encode("utf-8")).hexdigest()


def is_hashed_question(nonce: object, digest: object) -> bool:
    """Whether `nonce` and `digest` are of the form of a question that names its repository by a hash."""
    return isinstance(nonce, str) and isinstance(digest, str) and bool(_NONCE_FORM.fullmatch(nonce) and _NAME_HASH_FORM.fullmatch(digest))


def name_of_hash(names: Iterable[str], nonce: str, digest: str) -> str | None:
    """The one of `names` that `digest` stands for under `nonce`, or None."""
    return next((name for name in names if name_hash(nonce, name) == digest), None)


def listed_in_answer(status: int | None, body: dict) -> bool | None:
    """Whether the other machine says it lists the repository asked about; None for an answer that says neither (no answer, a version that does not take the
    question, anything else)."""
    known = body.get("repo_known") if status == 200 and body.get("ok") is True else None
    return known if isinstance(known, bool) else None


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
    and any other answer are not met. A commit newer than the one the process started at, had because no restart is coming, is said with the commit the clone is at."""
    machine, repo, commit = check.arguments
    if status is None:
        return Verdict(False, f"{machine} が答えなかった")
    if status != 200 or body.get("ok") is not True:
        return Verdict(False, f"{machine} が {status} を返した (版が古くて口が無い物も含む)")
    if body.get("repo_known") is not True:
        return Verdict(False, f"{machine} の一覧に {repo} が無い")
    shown = _shown_commit(body.get("at")) or "(不明)"
    if body.get("has") is not True:
        return Verdict(False, f"{machine} は {shown} で動いていて、 {commit} を含まない")
    if (clone_at := _shown_commit(body.get("clone_at"))) is not None:
        return Verdict(True, f"{machine} に置いてある版は {clone_at} で、 {commit} を含む ({shown} で起きたまま。 {commit} までの差に、 起き直しの要る物は無い)")
    return Verdict(True, f"{machine} は {shown} で動いていて、 {commit} を含む")


def _shown_commit(name: object) -> str | None:
    """The head of the commit `name` as a sentence repeats it, None for what is not the name of a commit."""
    return name[:COMMIT_SHOWN_CHARS] if isinstance(name, str) and name.isalnum() else None
