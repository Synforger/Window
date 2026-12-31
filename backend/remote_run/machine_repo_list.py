"""Read the list of repositories a person keeps on one machine, `<root>/config/platform/repos.toml`, for the check that a commit reached another machine
(`peer_has_commit`) and for nothing else: commands are run for the shared list alone (`repo_list.py`). A name this list alone holds never goes to another
machine as it is. Called by `deck/doors/commit_probe.py`, `deck/doors/peer_commit.py` and `deck/doors/check_write_door.py`.
"""
from __future__ import annotations

from pathlib import Path

from backend._common import paths
from backend.remote_run.repo_list import ListedRepo, listed_repos, rows_of

MACHINE_LIST_PATH = Path("config") / "platform" / "repos.toml"


def checkable_repos() -> dict[str, ListedRepo]:
    """The repositories a `peer_has_commit` check can be about on this machine: the rows of its own list that hold a path, with the shared list over them (a name
    both hold is the shared row). A machine with no list of its own has the shared ones."""
    root = paths.PLATFORM_ROOT
    own = rows_of(MACHINE_LIST_PATH) if root is not None and (root / MACHINE_LIST_PATH).is_file() else {}
    return {**own, **listed_repos()}
