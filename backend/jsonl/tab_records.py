"""Which conversation records each tab has had, kept after the tab closes: one JSON line `{"tab", "path", "parent"}` for every
record a tab was bound to. `parent` is the id of the tab that opened it when it is a child tab, and the empty text for any other
tab; a line written before the key existed has no `parent`, so its parent is not known. A child tab opened for Deck rows has
them in `rows` (`<book>#<number>`), which outlive the tab here. The bindings hold only the open tabs'
current record and `history.py` the last few ended ones, so the cost of a closed child's work could not be found otherwise.
Written by `jsonl_watcher.confirm_bind`, read by `tickets/ticket_tally_line.py` and `deck/doors/actual_fill.py`.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import NamedTuple, Sequence

from backend._common.paths import TAB_RECORDS_PATH

logger = logging.getLogger(__name__)


class Held(NamedTuple):
    """A record a tab was bound to. `parent` is None for a line written before the key existed (the parent is not known), the
    empty text for a tab that is no child's, else the parent's tab id. `rows` are the Deck rows the tab was opened for, empty
    for a tab that keeps none and for one whose lines were written before the key existed."""

    tab: str
    path: Path
    parent: str | None
    rows: tuple[str, ...] = ()


def add(tab: str, record: Path, parent: str = "", rows: Sequence[str] = ()) -> None:
    """Note that `tab` (a child of `parent`, when it is one, opened for the Deck rows `rows`) was bound to `record`. A failure
    is logged: the binding itself must go on."""
    try:
        TAB_RECORDS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with TAB_RECORDS_PATH.open("a", encoding="utf-8") as handle:
            line = {"tab": tab, "path": str(record), "parent": parent, **({"rows": list(rows)} if rows else {})}
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        logger.warning("tab_records: not written for %s", tab, exc_info=True)


def of(tab: str) -> list[Path]:
    """Every record noted for `tab`, each once, in the order they were first noted."""
    found: dict[str, Path] = {}
    try:
        with TAB_RECORDS_PATH.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("tab") == tab and isinstance(row.get("path"), str):
                    found.setdefault(row["path"], Path(row["path"]))
    except OSError:
        return []
    return list(found.values())


def of_every_tab() -> dict[str, list[Path]]:
    """`of` for every tab at once, from one reading of the file: the records noted for each tab, each once, in the order
    they were first noted."""
    found: dict[str, dict[str, Path]] = {}
    try:
        with TAB_RECORDS_PATH.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and isinstance(row.get("tab"), str) and isinstance(row.get("path"), str):
                    found.setdefault(row["tab"], {}).setdefault(row["path"], Path(row["path"]))
    except OSError:
        return {}
    return {tab: list(paths.values()) for tab, paths in found.items()}


def held_records() -> list[Held]:
    """Every line, each (tab, record) once: a line with a parent replaces an earlier one of the same pair that had none. The
    rows of a tab are those any of its lines names: they are fixed when it is opened. A caller that asks `keeping`,
    `descendants_of` or `unplaced` many times reads this once and hands it to them as `held`; None reads the file."""
    found: dict[tuple[str, str], Held] = {}
    kept: dict[str, tuple[str, ...]] = {}
    try:
        with TAB_RECORDS_PATH.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not (isinstance(row, dict) and isinstance(row.get("tab"), str) and isinstance(row.get("path"), str)):
                    continue
                parent = row.get("parent") if isinstance(row.get("parent"), str) else None
                if isinstance(row.get("rows"), list):
                    kept[row["tab"]] = tuple(dict.fromkeys(word for word in row["rows"] if isinstance(word, str)))
                key = (row["tab"], row["path"])
                if key not in found or (found[key].parent is None and parent is not None):
                    found[key] = Held(row["tab"], Path(row["path"]), parent)
    except OSError:
        return []
    return [held._replace(rows=kept.get(held.tab, ())) for held in found.values()]


def keeping(row: str, held: Sequence[Held] | None = None) -> list[Held]:
    """The records of the tabs that were opened for the Deck row `row` (`<book>#<number>`), each once."""
    return [record for record in (held_records() if held is None else held) if row in record.rows]


def descendants_of(tab: str, held: Sequence[Held] | None = None) -> list[Held]:
    """The records of the child tabs of `tab`, of their children and so on, each once, in the order they were first noted. A tab
    is a child of `tab` by the `parent` of a line; a line that has none is not followed (see `unplaced`)."""
    rows = held_records() if held is None else held
    family = {tab}
    while True:
        more = {row.tab for row in rows if row.parent in family} - family
        if not more:
            return [row for row in rows if row.tab != tab and row.tab in family]
        family |= more


def unplaced(held: Sequence[Held] | None = None) -> list[Held]:
    """The records whose line has no `parent` key: they were noted before the key existed, so whether they belong to a child of
    some tab is not known."""
    return [row for row in (held_records() if held is None else held) if row.parent is None]
