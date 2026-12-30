"""The tables of accounts received from the other machines, the last one of each, kept in a file of the data folder so that
a machine that sleeps or a restart leaves them. Reads and writes that file only. Used by `doors/peer_accounts.py` and
`doors/yardstick.py`.
"""
from __future__ import annotations

import json
import logging

from backend._common.paths import DATA_DIR
from backend._common.state import atomic_write_text
from backend.deck.rules.peer_table import PeerTable

logger = logging.getLogger(__name__)

PEER_ACCOUNTS_PATH = DATA_DIR / "deck_peer_accounts.json"


def read() -> dict[str, PeerTable]:
    """The table kept of each machine; none where the file is not there or cannot be read."""
    try:
        kept = json.loads(PEER_ACCOUNTS_PATH.read_text(encoding="utf-8"))
        tables = {machine: PeerTable.from_json(body, str(body["received_at"])) for machine, body in kept.items()}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        logger.warning("deck: the tables of the other machines cannot be read: %s", PEER_ACCOUNTS_PATH, exc_info=True)
        return {}
    return {machine: table for machine, table in tables.items() if table is not None}


def keep(machine: str, table: PeerTable) -> None:
    """Keep `table` as the last one of `machine`."""
    kept = {name: {**found.as_json(), "received_at": found.received_at} for name, found in {**read(), machine: table}.items()}
    PEER_ACCOUNTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(PEER_ACCOUNTS_PATH, json.dumps(kept, ensure_ascii=False))
