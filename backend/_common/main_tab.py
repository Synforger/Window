"""The tab that takes the messages of the other tabs for a fork: the tab the fork was made from.

A fork (= a tab with a `parent_id` that is no child tab) is a side conversation the operator closes when it is done, so what other
tabs and Deck have to say goes to the main tab, which stays. What the operator types on the fork's own screen does not pass here.
The id of a fork outlives it (= in a row it made, in the envelope of a message it sent), so closing a fork writes down which tab it
came from (`CLOSED_FORKS_PATH`, the newest `KEPT_FORKS`), and a message for the closed fork still finds the main tab.

Used by `routes/agent_messages.py` (a message of a tab), `deck/doors/` (a notice, the words of the sheet of a row) and
`terminal/tab_closing.py` (the writing down).
"""
from __future__ import annotations

import json
import logging
import threading

from backend._common.paths import CLOSED_FORKS_PATH
from backend._common.state import atomic_write_text, sessions_meta

logger = logging.getLogger(__name__)

#: How many closed forks are kept, the newest ones.
KEPT_FORKS = 2000

# One lock for the whole file (a change reads it first).
_lock = threading.Lock()


def main_tab_of(tab_id: str) -> str:
    """The tab that takes the messages for `tab_id`: for a fork, open or closed, the open tab at the end of the tabs it was made
    from (a fork of a fork goes up twice; a fork of a child tab ends at the child). Any other id, and a closed fork whose main tab is
    closed too, is answered as it is."""
    closed: dict[str, str] | None = None
    seen: set[str] = set()
    here: str | None = tab_id
    while here is not None and here not in seen:
        seen.add(here)
        meta = sessions_meta.get(here)
        if meta is not None:
            if meta.child or meta.parent_id is None or meta.parent_id not in sessions_meta:
                return here
            here = meta.parent_id
            continue
        closed = _load() if closed is None else closed
        here = closed.get(here)
    return tab_id


def note_closing(tab_id: str) -> None:
    """Before the tab `tab_id` is taken out of the table: when it is a fork, write down the tab it was made from. A file that
    cannot be written is logged and does not keep the tab open."""
    meta = sessions_meta.get(tab_id)
    if meta is None or meta.child or meta.parent_id is None:
        return
    with _lock:
        closed = _load()
        closed.pop(tab_id, None)
        closed[tab_id] = meta.parent_id
        try:
            atomic_write_text(CLOSED_FORKS_PATH, json.dumps(dict(list(closed.items())[-KEPT_FORKS:]), indent=2))
        except OSError:
            logger.warning("the main tab of a closed fork could not be written down: %s", tab_id, exc_info=True)


def _load() -> dict[str, str]:
    try:
        closed = json.loads(CLOSED_FORKS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.warning("the closed forks could not be read, starting them again: %s", CLOSED_FORKS_PATH)
        return {}
    return {fork: main for fork, main in closed.items() if isinstance(main, str)} if isinstance(closed, dict) else {}
