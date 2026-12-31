"""Whether the version of a listed repository that runs on this machine contains a commit, and whether a commit is on the branch the running copy follows: git over
the local clone alone (`rules/peer_commit_rules.py` makes the commands, `doors/check_probe.py` runs them), no network and nothing written. The one clone whose running
version is not its head is the one this backend runs from: it runs the commit the process started at (`keep_started_commit`, at the start of the backend), though its
files may have moved on since. A newer commit counts for it too once the clone is at it and nothing a restart follows differs, since no restart is then coming.
A question by name is answered from the shared list alone (`answer`); one by a hash from the machine's own list too (`answer_hashed`).
Used by `routes/deck_peer.py`, `doors/check_write_door.py` and `deck/loops.py`.
"""
from __future__ import annotations

import logging
from pathlib import Path

from backend.deck.doors.check_probe import Runner, run_command
from backend.deck.rules import peer_commit_rules
from backend.remote_run.machine_repo_list import checkable_repos
from backend.remote_run.repo_list import ListedRepo, listed_repos

logger = logging.getLogger(__name__)

# A file of the code that is running: the clone that holds it is the backend's own.
CODE_FILE = Path(__file__).resolve()

_started_commit: str | None = None


def keep_started_commit(*, code: Path = CODE_FILE, run: Runner = run_command) -> None:
    """Keep the commit the backend's own clone is at, as the version this process runs. Called once, at the start of the process."""
    global _started_commit
    _started_commit = _head(code.parent, run)
    if _started_commit is None:
        logger.warning("deck commit probe: the commit this process started at cannot be read")


def answer(repo: str, commit: str, *, code: Path = CODE_FILE, run: Runner = run_command) -> dict:
    """What this machine answers for `repo` and `commit`: `{repo_known: False}` alone for a repository the shared list does not name, else
    `{repo_known: True, has, at}` with `at` the commit of the version that runs here (None when it cannot be read), and `clone_at`, the commit the
    clone is at, only when the commit counts because no restart is coming."""
    return _answer_for(listed_repos().get(repo), commit, code, run)


def answer_hashed(nonce: str, repo_hash: str, commit: str, *, code: Path = CODE_FILE, run: Runner = run_command) -> dict:
    """`answer` for a question that names its repository by a hash: a repository of either list of this machine. A hash that fits none is answered
    `{repo_known: False}` alone, and nothing is written down."""
    listed = checkable_repos()
    name = peer_commit_rules.name_of_hash(listed, nonce, repo_hash)
    return _answer_for(None if name is None else listed[name], commit, code, run)


def _answer_for(listed: ListedRepo | None, commit: str, code: Path, run: Runner) -> dict:
    if listed is None:
        return {"repo_known": False}
    own = _runs_from(listed.clone, code)
    running = _started_commit if own else _head(listed.clone, run)
    full = _resolve(listed.clone, commit, run)
    if running is None or full is None:
        return {"repo_known": True, "has": False, "at": running}
    if _contains(listed.clone, full, running, run):
        return {"repo_known": True, "has": True, "at": running}
    clone_at = _head_without_restart(listed, full, running, run) if own else None
    if clone_at is None:
        return {"repo_known": True, "has": False, "at": running}
    return {"repo_known": True, "has": True, "at": running, "clone_at": clone_at}


def on_followed_branch(listed: ListedRepo, commit: str, *, run: Runner = run_command) -> bool:
    """Whether `commit` is on the branch the running copy follows, as this machine's clone last saw it at `origin` (its head for a row that names no branch).
    False also when the clone does not know the commit."""
    full = _resolve(listed.clone, commit, run)
    followed = f"refs/remotes/origin/{listed.branch}" if listed.branch else "HEAD"
    return full is not None and _contains(listed.clone, full, followed, run)


def _runs_from(clone: Path, code: Path) -> bool:
    """Whether `clone` is the clone that holds `code`: a listed folder that holds another clone with the code in it is not."""
    if not code.is_relative_to(clone):
        return False
    return not any((folder / ".git").exists() for folder in code.parents if folder != clone and folder.is_relative_to(clone))


def _head_without_restart(listed: ListedRepo, commit: str, running: str, run: Runner) -> str | None:
    """The commit the clone is at when that is `commit` or past it and nothing a restart follows differs between `running` and `commit`, else None."""
    head = _head(listed.clone, run) if listed.restart_on else None
    if head is None or not _contains(listed.clone, commit, head, run):
        return None
    command = peer_commit_rules.same_paths_command(listed.clone, running, commit, listed.restart_on, listed.restart_ignore)
    return head if run(command).exit_code == peer_commit_rules.GIT_YES_CODE else None


def _head(folder: Path, run: Runner) -> str | None:
    result = run(peer_commit_rules.head_command(folder))
    return result.output.strip() or None if result.exit_code == peer_commit_rules.GIT_YES_CODE else None


def _resolve(clone: Path, commit: str, run: Runner) -> str | None:
    result = run(peer_commit_rules.resolve_command(clone, commit))
    return peer_commit_rules.resolved_commit(commit, result.output, result.exit_code)


def _contains(clone: Path, commit: str, running: str, run: Runner) -> bool:
    return run(peer_commit_rules.contains_command(clone, commit, running)).exit_code == peer_commit_rules.GIT_YES_CODE
