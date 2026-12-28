"""The answers this machine still has to take for a talk, one file each in `waits_dir()`, so that a restart of the backend does not lose them.
The machine of the tab keeps them, wherever the book is. A wait holds the words that mark the turn in the record, never an answer that was not
judged: `reply` is set only once the guard let it pass and the machine that keeps the book has not taken it yet.

Used by `doors/talk_replies.py` and `doors/talk_delivery.py`.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

from backend._common import paths
from backend._common.state import atomic_write_text

logger = logging.getLogger(__name__)

#: How many rows of records that a talk has taken are remembered, so that the same row answers no second talk.
USED_ROWS_KEPT = 200
_USED_ROWS_NAME = "used_rows.list"


@dataclass(slots=True)
class TalkWait:
    """`tab` is a tab of this machine, `keeper` the machine that keeps the book (None: this one), `needle` the text whose row in the record
    starts the wait for the answer, `since` the time (unix seconds) before which no row counts, `conversation` the tab's conversation the words
    went into (None when it is not known which). `claimed` says the answer is being judged; `state` and `reply` what is owed to the keeper."""

    key: str
    book: str
    item: int
    talk: int
    tab: str
    keeper: str | None
    needle: str
    via: str
    since: float
    conversation: str | None = None
    claimed: bool = False
    state: str | None = None
    reply: str | None = None


def waits_dir() -> Path:
    """The folder of the waits (read through `paths.DATA_DIR` when used, so that a test that moves the data folder moves it too)."""
    return paths.DATA_DIR / "deck_talk_waits"


def keep(wait: TalkWait) -> None:
    folder = waits_dir()
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write_text(folder / f"{wait.key}.json", json.dumps(asdict(wait), ensure_ascii=False))


def remove(key: str) -> None:
    (waits_dir() / f"{key}.json").unlink(missing_ok=True)


def read(key: str) -> TalkWait | None:
    try:
        return TalkWait(**json.loads((waits_dir() / f"{key}.json").read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError):
        logger.warning("the wait %s for an answer could not be read", key)
        return None


def all_waits() -> list[TalkWait]:
    """Every wait of this machine, the oldest first."""
    folder = waits_dir()
    found = [wait for path in (folder.glob("*.json") if folder.is_dir() else ()) if (wait := read(path.stem)) is not None]
    return sorted(found, key=lambda wait: (wait.since, wait.talk))


def of_tab(tab_id: str) -> list[TalkWait]:
    return [wait for wait in all_waits() if wait.tab == tab_id]


def used_rows() -> frozenset[str]:
    try:
        return frozenset((waits_dir() / _USED_ROWS_NAME).read_text(encoding="utf-8").split())
    except OSError:
        return frozenset()


def use_row(row_id: str) -> None:
    if not row_id:
        return
    folder = waits_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / _USED_ROWS_NAME
    kept = path.read_text(encoding="utf-8").split() if path.is_file() else []
    atomic_write_text(path, "\n".join([*kept, row_id][-USED_ROWS_KEPT:]))
