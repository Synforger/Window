"""What this machine keeps of each other machine's tabs, in one file of its state folder (`PEER_TABS_PATH`, 600): the
chosen rows, so that a restart of the backend still lists them before any machine has answered, and what was done on
this screen that only this machine knows. Read and written by `peer_board.py`.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field

from backend._common.paths import PEER_TABS_PATH
from backend._common.state import atomic_write_text
from backend._common.tab_id import is_tab_id

logger = logging.getLogger(__name__)


@dataclass
class KeptMachine:
    """What the file holds of one machine."""

    #: The chosen rows of its tab list; None when the list was never read.
    rows: list[dict] | None = None
    #: The tabs pinned on this screen's list, whose pins stay while they may be open.
    pinned: frozenset[str] = field(default_factory=frozenset)
    #: The tabs made from this screen, listed whatever their tier until they are closed.
    made: frozenset[str] = field(default_factory=frozenset)


def load() -> dict[str, KeptMachine]:
    """What the file holds of each machine. A missing file is none; a file that cannot be read is read as none too (and
    said in the log), never as an error that stops the backend."""
    try:
        stored = json.loads(PEER_TABS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.warning("peer tabs: the file could not be read, starting with none: %s", PEER_TABS_PATH)
        return {}
    if not isinstance(stored, dict):
        logger.warning("peer tabs: the file is not a table of machines, starting with none: %s", PEER_TABS_PATH)
        return {}
    return {name: _machine(entry) for name, entry in stored.items() if isinstance(entry, (dict, list))}


def save(machines: dict[str, KeptMachine]) -> None:
    """Replace the file with `machines` (by name), whole or not at all."""
    stored = {name: {"rows": kept.rows, "pinned": sorted(kept.pinned), "made": sorted(kept.made)}
              for name, kept in machines.items()}
    try:
        atomic_write_text(PEER_TABS_PATH, json.dumps(stored, ensure_ascii=False))
        os.chmod(PEER_TABS_PATH, 0o600)
    except OSError:
        logger.warning("peer tabs: the file could not be written (a restart will not list the tabs until the machines "
                       "answer): %s", PEER_TABS_PATH, exc_info=True)


def _machine(entry: dict | list) -> KeptMachine:
    """One machine's entry; a list is the rows alone, as builds before wrote it."""
    if isinstance(entry, list):
        entry = {"rows": entry}
    rows = entry.get("rows")
    if isinstance(rows, list):
        rows = [row for row in rows if isinstance(row, dict) and is_tab_id(str(row.get("id")))]
    else:
        rows = None
    return KeptMachine(rows=rows, pinned=_ids(entry.get("pinned")), made=_ids(entry.get("made")))


def _ids(value: object) -> frozenset[str]:
    return frozenset(tab for tab in value if is_tab_id(str(tab))) if isinstance(value, list) else frozenset()
