"""Read the platform's shared list of repositories, `<root>/manifest/repos.toml`: the ones this machine runs commands in and whose names it sends to another machine.

The list a person keeps on one machine (`config/platform/repos.toml`) is no part of it, so a repository that belongs to one
person or to a company boundary is never in it; `machine_repo_list.py` reads that one, for the check of a commit on another machine alone.
Called by `routes/remote_run.py`, `machine_repo_list.py`, `deck/doors/commit_probe.py`, `deck/doors/peer_commit.py` and `deck/doors/check_write_door.py`.
"""
from __future__ import annotations

import logging
import tomllib
from dataclasses import dataclass
from pathlib import Path

from backend._common import paths

logger = logging.getLogger(__name__)

LIST_PATH = Path("manifest") / "repos.toml"


@dataclass(frozen=True, slots=True)
class ListedRepo:
    """One row of the list: where the clone is, the branch the running copy follows (None when the row names none) and the paths of the repository whose
    change restarts its resident services, apart from `restart_ignore` (both empty when the row names none)."""

    clone: Path
    branch: str | None = None
    restart_on: tuple[str, ...] = ()
    restart_ignore: tuple[str, ...] = ()


def listed_repos() -> dict[str, ListedRepo]:
    """The name of each repository of the shared list → its row (the rows of `rows_of`)."""
    return rows_of(LIST_PATH)


def rows_of(list_path: Path) -> dict[str, ListedRepo]:
    """The name of each repository of the list at `list_path` (from the platform root) → its row. Empty without a platform root or with a list that cannot be
    read. A row without a path of its own, or whose path leaves the platform root, is left out."""
    root = paths.PLATFORM_ROOT
    if root is None:
        return {}
    try:
        rows = tomllib.loads((root / list_path).read_text(encoding="utf-8")).get("repo", [])
    except (OSError, tomllib.TOMLDecodeError) as error:
        logger.warning("repo list: %s cannot be read: %s", list_path, error)
        return {}
    listed: dict[str, ListedRepo] = {}
    for row in rows if isinstance(rows, list) else []:
        name, path = (row.get("name"), row.get("path")) if isinstance(row, dict) else (None, None)
        if not (isinstance(name, str) and isinstance(path, str) and path):
            continue
        clone = (root / path).resolve()
        if not clone.is_relative_to(root.resolve()):
            continue
        branch = row.get("branch")
        listed[name] = ListedRepo(clone, branch if isinstance(branch, str) and branch else None,
                                  _words(row.get("restart_on")), _words(row.get("restart_ignore")))
    return listed


def known_repos() -> dict[str, Path]:
    """The name of each listed repository → where its clone is (the rows of `listed_repos`)."""
    return {name: row.clone for name, row in listed_repos().items()}


def _words(value: object) -> tuple[str, ...]:
    return tuple(word for word in value if isinstance(word, str) and word) if isinstance(value, list) else ()
