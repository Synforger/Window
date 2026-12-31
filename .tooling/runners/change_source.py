"""Read what a change touches from git: the paths that differ from the branch it will be merged into, or from a commit.

Used by select_tests.py. The comparison is the work tree (staged, unstaged and new files included) against the
merge-base with the base branch as fetched from the remote just now, or, when the caller names the commit a run
starts from (`since`), against that commit as this clone has it, with no fetch. When that cannot be read, the reason
comes back instead of the paths, and the caller runs every test. The commit compared with comes with the paths, and
`read_text_at` reads a file as that commit holds it.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

REPO_CHOICES = ".tooling/repo/repo-choices.yaml"
DEFAULT_BASE_BRANCH = "develop"
DEFAULT_REMOTE = "origin"
FETCH_TIMEOUT_SECONDS = 30
# The commit a push event names as its `before` when the branch is new.
ZERO_COMMIT = re.compile(r"^0+$")
# The same shape of a line that `task pr:create` reads with shell and the sync reads for ci.yml (ci_choices.py).
BASE_BRANCH_LINE = re.compile(r"^base_branch:[ \t]*[\"']?([^\"'#\s]+)[\"']?[ \t]*(#.*)?$", re.MULTILINE)


class ChangeSet(NamedTuple):
    """The changed paths from the repository's root and the commit they differ from, or why they could not be read.
    `added` are those of the paths that the commit does not hold."""

    paths: tuple[str, ...]
    unreadable_reason: str | None = None
    base_commit: str = ""
    added: frozenset[str] = frozenset()


def read_base_branch(root: Path) -> str:
    """The branch the repository's pull requests go to: its `base_branch` choice, develop without one."""
    choices = root / REPO_CHOICES
    found = BASE_BRANCH_LINE.search(choices.read_text(encoding="utf-8")) if choices.is_file() else None
    return found[1] if found else DEFAULT_BASE_BRANCH


def run_git(root: Path, *arguments: str, timeout_seconds: float | None = None) -> subprocess.CompletedProcess[str]:
    """Run git in the repository, never asking for a password."""
    environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true"}
    return subprocess.run(["git", "-C", str(root), *arguments], capture_output=True, encoding="utf-8", check=False,
                          timeout=timeout_seconds, env=environment)


def fetch_base(root: Path, remote: str, base_branch: str) -> str | None:
    """Fetch the base branch; the reason it could not be fetched, or None."""
    refspec = f"+refs/heads/{base_branch}:refs/remotes/{remote}/{base_branch}"
    try:
        fetched = run_git(root, "fetch", "--quiet", remote, refspec, timeout_seconds=FETCH_TIMEOUT_SECONDS)
    except (subprocess.TimeoutExpired, OSError) as error:
        return f"could not fetch {remote}/{base_branch}: {type(error).__name__}"
    if fetched.returncode != 0:
        lines = fetched.stderr.strip().splitlines()
        return f"could not fetch {remote}/{base_branch}: {lines[-1] if lines else f'git exited {fetched.returncode}'}"
    return None


def read_changes(root: Path, base_branch: str, *, remote: str = DEFAULT_REMOTE, fetch: bool = True,
                 since: str | None = None) -> ChangeSet:
    """The paths that differ from the merge-base with `<remote>/<base_branch>`, fetched first unless `fetch` is off
    (then the ref as it is here, and no ref reads as unreadable). With `since`, the paths that differ from that
    commit instead: a commit that is all zeros (a new branch) or that this clone does not hold reads as unreadable."""
    if since:
        return read_changes_since(root, since)
    reason = fetch_base(root, remote, base_branch) if fetch else None
    if reason:
        return ChangeSet((), reason)
    if run_git(root, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{base_branch}").returncode != 0:
        return ChangeSet((), f"no {remote}/{base_branch} here to compare with")
    base = run_git(root, "merge-base", "HEAD", f"{remote}/{base_branch}")
    if base.returncode != 0:
        return ChangeSet((), f"no common commit of HEAD and {remote}/{base_branch} (a shallow checkout?)")
    return list_changes(root, base.stdout.strip())


def read_changes_since(root: Path, since: str) -> ChangeSet:
    """The paths that differ from the commit `since`, as this clone has it."""
    if ZERO_COMMIT.match(since):
        return ChangeSet((), "the run starts from no commit (a new branch)")
    held = run_git(root, "rev-parse", "--verify", "--quiet", f"{since}^{{commit}}")
    if held.returncode != 0:
        return ChangeSet((), f"no commit {since} here to compare with (a shallow checkout, or a rewritten branch?)")
    return list_changes(root, held.stdout.strip())


def list_changes(root: Path, base_commit: str) -> ChangeSet:
    """The paths of the work tree that differ from `base_commit`, new files included."""
    differing = run_git(root, "diff", "--name-only", "--no-renames", "-z", base_commit)
    added = run_git(root, "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", base_commit)
    unseen = run_git(root, "ls-files", "--others", "--exclude-standard", "-z")
    if any(listed.returncode != 0 for listed in (differing, added, unseen)):
        return ChangeSet((), "git could not list the changed paths")
    # A file taken out of the index alone is unseen by git and still held by the commit, so it is no added one.
    held = _split(differing.stdout) - _split(added.stdout)
    paths = _split(differing.stdout) | _split(unseen.stdout)
    return ChangeSet(tuple(sorted(paths)), base_commit=base_commit, added=frozenset(paths - held))


def _split(listed: str) -> set[str]:
    """The paths of a list git ends with NULs."""
    return {path for path in listed.split("\0") if path}


def read_text_at(root: Path, commit: str, path: str) -> str | None:
    """The text of the file at `path` as `commit` holds it: empty when it holds no such file, None when git cannot
    give it or it is not UTF-8."""
    try:
        listed = run_git(root, "ls-tree", "--name-only", commit, "--", path)
        if listed.returncode != 0:
            return None
        if not listed.stdout:
            return ""
        shown = run_git(root, "show", f"{commit}:{path}")
    except UnicodeDecodeError:
        return None
    return shown.stdout if shown.returncode == 0 else None
