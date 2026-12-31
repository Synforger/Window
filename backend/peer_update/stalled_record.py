"""Reads which repositories the platform's update has not brought up to date, from the update's own record.

Read by `routes/platform_update.py`. The record is `<platform root>/state/platform/update.json`; its entry of a repository
holds `stalled` = `{"why", "since", "runs"}` while the runs leave it behind (the platform's `manifest/README.md`, "How long
a repository has been behind"). The file is the update's: it is only read here, never written.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from backend.peer_update.kickstart import platform_state_path

#: The record of the platform's update, in its state folder.
RECORD_NAME = "update.json"


@dataclass(frozen=True)
class Stalled:
    """One repository left behind: `since` is the record's own text and `since_epoch` the same moment in epoch seconds."""

    repo: str
    why: str
    since: str
    since_epoch: float
    runs: int


def record_path() -> Path:
    """Where the update writes its record."""
    return platform_state_path(RECORD_NAME)


def read_stalled() -> list[Stalled]:
    """Every repository the record says is behind; empty when the record is missing or cannot be read. An entry whose
    `stalled` is not in the record's shape is left out alone."""
    try:
        repos = json.loads(record_path().read_text(encoding="utf-8"))["repos"]
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError):
        return []
    if not isinstance(repos, dict):
        return []
    read = (_stalled_of(repo, entry) for repo, entry in repos.items())
    return [stalled for stalled in read if stalled is not None]


def _stalled_of(repo: str, entry: object) -> Stalled | None:
    stalled = entry.get("stalled") if isinstance(entry, dict) else None
    if not isinstance(stalled, dict):
        return None
    why, since, runs = stalled.get("why"), stalled.get("since"), stalled.get("runs")
    if not isinstance(why, str) or not isinstance(since, str) or not isinstance(runs, int):
        return None
    try:
        since_epoch = datetime.fromisoformat(since).timestamp()
    except (ValueError, OverflowError, OSError):
        return None
    return Stalled(repo, why, since, since_epoch, runs)
