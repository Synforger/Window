"""The lines the operator's screen says under a refused decision of a proposal, one for each refused entry, from the screen's own words. Pure.

The twin of `refusedEntries` and `refusedLine` of `frontend/src/features/deck/refusedRows.js`: `words` is the screen's dictionary (`frontend/src/i18n/ja.json`), and both
are held to the same cases by `frontend/tests/features/deck/refusedLines.json`. Used by `doors/refused_press.py`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping, Sequence

#: `personal#21 項目 1`: the book, the number of the row and the number of the entry (`Refused.rows`).
_PLACE = re.compile(r"#(\d+)\s+項目\s+(\d+)")

#: The words of the codes that say the same whatever follows the colon.
_PLAIN_WORDS = {"evidence_required": "deck.refused_evidence", "waiting_on_left": "deck.refused_waiting", "parent_must_be": "deck.refused_parent_must_be"}
#: The words of the codes that name a row after the colon.
_ROW_WORDS = {"dependency_open": "deck.refused_dependency", "parent_closed": "deck.refused_parent_closed", "open_row_below": "deck.refused_open_below"}


@dataclass(frozen=True, slots=True)
class RefusedEntry:
    """An entry of a proposal a decision was refused for, with the codes it was refused with."""

    item_id: int
    entry_id: int
    codes: tuple[str, ...]


def refused_entries(rows: Mapping[str, Sequence[str]]) -> list[RefusedEntry]:
    """The entries `rows` (`Refused.rows`: each code with the places it was refused for) is about, in the order they are first named."""
    found: dict[tuple[int, int], list[str]] = {}
    for code, places in rows.items():
        for place in places:
            if hit := _PLACE.search(place):
                found.setdefault((int(hit[1]), int(hit[2])), []).append(code)
    return [RefusedEntry(item_id, entry_id, tuple(codes)) for (item_id, entry_id), codes in found.items()]


def _say(words: Mapping[str, str], key: str, **values: object) -> str:
    text = words.get(key, key)
    for name, value in values.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def refused_line(entry: RefusedEntry, title: str, words: Mapping[str, str]) -> str:
    """One line for a refused entry, with the title of its row (its number when there is none to say)."""
    fields: list[str] = []
    others: list[str] = []
    for code in entry.codes:
        head, _, rest = code.partition(":")
        if head == "missing_field":
            fields.append(words.get(f"deck.sheet_f_{rest}", rest))
        elif head in _PLAIN_WORDS:
            others.append(_say(words, _PLAIN_WORDS[head]))
        elif head in _ROW_WORDS:
            others.append(_say(words, _ROW_WORDS[head], id=rest))
        else:
            others.append(_say(words, "deck.refused_other", code=code))
    separator = _say(words, "deck.refused_sep")
    why = [*([_say(words, "deck.refused_empty", fields=separator.join(fields))] if fields else []), *others]
    return _say(words, "deck.refused_row", title=title or f"#{entry.item_id}", why=separator.join(why))


def refused_head(count: int, words: Mapping[str, str]) -> str:
    """The line the card of a proposal says above the lines of the refused entries."""
    return _say(words, "deck.proposal_refused_head", count=count)
