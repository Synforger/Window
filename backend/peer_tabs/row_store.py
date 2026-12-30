"""The chosen rows of each machine's tabs, kept in one file of this machine's state folder (`PEER_TABS_PATH`, 600) so that
a restart of the backend still lists them before any machine has answered. Read and written by `peer_board.py`.
"""
from __future__ import annotations

import json
import logging
import os

from backend._common.paths import PEER_TABS_PATH
from backend._common.state import atomic_write_text
from backend._common.tab_id import is_tab_id

logger = logging.getLogger(__name__)


def load() -> dict[str, list[dict]]:
    """The rows of each machine in the file. A missing file is none; a file that cannot be read is read as none too (and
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
    return {name: [row for row in rows if isinstance(row, dict) and is_tab_id(str(row.get("id")))]
            for name, rows in stored.items() if isinstance(rows, list)}


def save(rows: dict[str, list[dict]]) -> None:
    """Replace the file with `rows` (machine name → rows), whole or not at all."""
    try:
        atomic_write_text(PEER_TABS_PATH, json.dumps(rows, ensure_ascii=False))
        os.chmod(PEER_TABS_PATH, 0o600)
    except OSError:
        logger.warning("peer tabs: the file could not be written (a restart will not list the tabs until the machines "
                       "answer): %s", PEER_TABS_PATH, exc_info=True)
