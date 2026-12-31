"""Reads the saved tab list (`session_meta.json`), falls back on the copy kept beside it, and keeps a file aside before
anything is written over it. Used by `_common/state.py`, which writes the list and its copy.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class SavedRows:
    """The rows of one file that reads as a tab list, and its text as read."""
    rows: list
    text: str


@dataclass(frozen=True)
class LoadedTabList:
    """What a start reads. `saved` is None when there is nothing to read the tabs from. `list_problem` says why the list
    itself was not used (None when it was, and on a first start); `copy_problem` why its copy was not, when it was
    needed. `kept_aside` names the files that were moved out of the way."""
    saved: SavedRows | None
    list_problem: str | None = None
    copy_problem: str | None = None
    kept_aside: tuple[Path, ...] = ()


def copy_path(path: Path) -> Path:
    """Where the copy of the list at `path` is kept."""
    return path.with_name(f"{path.stem}.backup{path.suffix}")


def set_aside(path: Path) -> Path:
    """Move the file to a name of its own in the same folder, which nothing writes again. → that name. A file that cannot
    be moved raises `OSError`, so that nothing goes on to write over it."""
    kept = path.with_name(f"{path.name}.broken-{datetime.now():%Y%m%d-%H%M%S-%f}")
    os.rename(path, kept)
    return kept


def _read(path: Path) -> SavedRows:
    """The file as a tab list. Raises `OSError` when it cannot be read and `ValueError` when it is not one: not JSON, not
    a list, or a list with rows none of which has a tab's id and agent."""
    text = path.read_text(encoding="utf-8")
    rows = json.loads(text)
    if not isinstance(rows, list):
        raise ValueError("it is not a list")
    if rows and not any(isinstance(row, dict) and isinstance(row.get("id"), str) and isinstance(row.get("agent_id"), str)
                        for row in rows):
        raise ValueError("no row of it is a tab")
    return SavedRows(rows, text)


def load(path: Path) -> LoadedTabList:
    """The list at `path`, or its copy when the list is gone or cannot be read. A file that cannot be read is set aside."""
    kept_aside: list[Path] = []
    try:
        return LoadedTabList(_read(path))
    except FileNotFoundError:
        if not copy_path(path).exists():
            return LoadedTabList(None)
        list_problem = "it is gone"
    except (OSError, ValueError) as error:
        list_problem = f"{type(error).__name__}: {error}"
        kept_aside.append(set_aside(path))
    try:
        return LoadedTabList(_read(copy_path(path)), list_problem, None, tuple(kept_aside))
    except FileNotFoundError:
        copy_problem = "there is none"
    except (OSError, ValueError) as error:
        copy_problem = f"{type(error).__name__}: {error}"
        kept_aside.append(set_aside(copy_path(path)))
    return LoadedTabList(None, list_problem, copy_problem, tuple(kept_aside))
