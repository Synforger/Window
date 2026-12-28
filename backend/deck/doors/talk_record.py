"""The rows of a tab's conversation record that were written since words were given to the tab, and which conversation the tab is in. Reads only;
what the rows say is `doors/talk_turn.py`'s. Used by `doors/talk_replies.py` and `doors/talk_delivery.py`.
"""
from __future__ import annotations

import json
import logging

from backend.jsonl.jsonl_tail import parse_jsonl_timestamp
from backend.routes.agent_messages import lines_from_the_end
from backend.terminal.runner import jsonl_path_for_session

logger = logging.getLogger(__name__)

#: How far before the words were given the rows are still read, for a row written a little out of order.
READ_MARGIN_SEC = 60.0


def conversation_of(tab_id: str) -> str | None:
    """The id of the conversation the tab's claude writes, None while it is not known."""
    record = jsonl_path_for_session(tab_id)
    return record.stem if record is not None else None


def stamp_of(tab_id: str) -> tuple[str, int, int] | None:
    """The record of the tab as `(path, size, time of its last write)`, so that a look can tell it has nothing new to read; None with no record."""
    record = jsonl_path_for_session(tab_id)
    if record is None:
        return None
    try:
        found = record.stat()
    except OSError:
        return None
    return str(record), found.st_size, found.st_mtime_ns


def rows_since(tab_id: str, since: float) -> list[dict]:
    """The rows of the tab's record written from a little before `since` (unix seconds), the oldest first; [] when it cannot be read."""
    record = jsonl_path_for_session(tab_id)
    if record is None:
        return []
    found: list[dict] = []
    try:
        for raw in lines_from_the_end(record):
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            stamp = parse_jsonl_timestamp(row.get("timestamp"))
            if stamp is not None and stamp < since - READ_MARGIN_SEC:
                break
            found.append(row)
    except OSError:
        logger.warning("deck talks: the record of tab %s could not be read", tab_id)
        return []
    found.reverse()
    return found
