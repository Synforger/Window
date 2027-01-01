"""What the watch for a stall keeps between two looks (`rules/slip_watch.py`): one JSON file, read and written under one lock. A file that is not there
or cannot be read is a first look: `finish` is None and no pull request is told.

Used by `doors/slip_watch_door.py`.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass

from backend._common.paths import DECK_SLIP_WATCH_PATH
from backend._common.state import atomic_write_text
from backend.deck.rules.slip_watch import FinishMemory

logger = logging.getLogger(__name__)

_lock = threading.Lock()


@dataclass(frozen=True, slots=True)
class Kept:
    finish: FinishMemory | None = None
    pulls: tuple[tuple[str, int], ...] = ()


def load() -> Kept:
    with _lock:
        try:
            record = json.loads(DECK_SLIP_WATCH_PATH.read_text(encoding="utf-8"))
            return Kept(_finish_of(record["finish"]), tuple((str(repo), int(number)) for repo, number in record["pulls"]))
        except FileNotFoundError:
            return Kept()
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            logger.warning("deck slip watch record could not be read, starting it again: %s", DECK_SLIP_WATCH_PATH)
            return Kept()


def save(kept: Kept) -> None:
    finish = kept.finish
    record = {"finish": None if finish is None else {
        "now_ms": finish.now_ms, "books": finish.books, "open": sorted(finish.open), "read": sorted(finish.read), "slip_ms": finish.slip_ms,
        "told_ms": finish.told_ms, "told": sorted(finish.told), "spent": dict(finish.spent)}, "pulls": [list(key) for key in kept.pulls]}
    with _lock:
        DECK_SLIP_WATCH_PATH.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(DECK_SLIP_WATCH_PATH, json.dumps(record, ensure_ascii=False, indent=2))


def _finish_of(record: dict | None) -> FinishMemory | None:
    if record is None:
        return None
    books = [{"name": str(book["name"]), "items": [dict(item) for item in book["items"]], "links": [dict(link) for link in book["links"]]}
             for book in record["books"]]
    return FinishMemory(float(record["now_ms"]), books, frozenset(record["open"]), frozenset(record["read"]),
                        float(record["slip_ms"]), float(record["told_ms"]), frozenset(record["told"]),
                        {str(key): float(ms) for key, ms in record["spent"].items()})
