"""Find the one served file that a tier folder of the page origin holds at a given path.

Called by `backend/routes/files.py`. This file reads folders, and only the chain of tier folders
(`<folder>/<group>/<name>/<group>/<name>…`): the time it takes grows with the number of tiers, not with the number of
files below the page origin.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from backend.page_url.moved_page import MovedPage

logger = logging.getLogger(__name__)


def search_tier_folders(folder: Path, page: MovedPage, tier_groups: tuple[str, ...],
                        served_file: Callable[[str], Path | None], limit_sec: float) -> str | None:
    """The path inside `folder` of the only served file at `page.tail` below a tier folder.

    None when there is none, when there is more than one, and when the time is up before every folder was read.

    folder (Path): the page origin's folder
    served_file (Callable[[str], Path | None]): the file served at a path inside `folder`, None when none is
    """
    deadline = time.monotonic() + limit_sec
    found: dict[Path, str] = {}
    for tier in _tier_folders(folder, _starts(folder, page.root), tier_groups):
        if time.monotonic() >= deadline:
            logger.warning("moved page: gave up after %.2fs, the tier folders were not all read", limit_sec)
            return None
        path = f"{tier}/{page.tail}" if tier else page.tail
        # asked first without resolving anything: nearly every tier folder has no such file
        if not os.path.isfile(folder / path):
            continue
        file = served_file(path)
        if file is not None:
            found.setdefault(file, path)
            if len(found) > 1:
                return None
    return next(iter(found.values()), None)


def _starts(folder: Path, root: str | None) -> list[str]:
    """The folders (inside `folder`) whose tiers are read: `root`, or `folder` itself and each folder right in it."""
    return [root] if root is not None else ["", *_folder_names(folder)]


def _tier_folders(folder: Path, starts: list[str], tier_groups: tuple[str, ...]) -> Iterator[str]:
    """Each of `starts` and every tier folder below it, as paths inside `folder`."""
    waiting = list(starts)
    while waiting:
        tier = waiting.pop()
        yield tier
        for group in tier_groups:
            holder = f"{tier}/{group}" if tier else group
            waiting.extend(f"{holder}/{name}" for name in _folder_names(folder / holder))


def _folder_names(folder: Path) -> list[str]:
    """The names of the folders right in `folder`, links left out (= one may lead round in a circle)."""
    try:
        with os.scandir(folder) as entries:
            return [entry.name for entry in entries if entry.is_dir(follow_symlinks=False)]
    except OSError:
        return []
