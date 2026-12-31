"""The table of what stands just under each row of a book, by `parent_id` and by the lines that tie a row to a theme or a milestone, laid out once so that a pass
over many rows does not look through every row and every line again for each of them. Pure. Used by `rules/rows_under.py` and by the passes that ask what is under many
rows (`rules/situation.py`, `rules/theme_counts.py`, `rules/milestone_progress.py`).
"""
from __future__ import annotations

from collections import deque
from typing import Sequence

from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.vocabulary import Level, LinkKind

#: The kind of line that puts a row under a row of this level.
_TIE_KINDS = {Level.GOAL: LinkKind.THEME, Level.MILESTONE: LinkKind.MILESTONE}


def children_of(items: Sequence[Item]) -> dict[int, list[Item]]:
    """The rows just under each row, by the id of the row above (the order of `items`)."""
    found: dict[int, list[Item]] = {}
    for item in items:
        if item.parent_id is not None:
            found.setdefault(item.parent_id, []).append(item)
    return found


class RowTree:
    """What is under the rows of one book. Made of every row and every line of it; it does not follow later changes of either."""

    def __init__(self, items: Sequence[Item], links: Sequence[Link]) -> None:
        self.children = children_of(items)
        tied_ids: dict[tuple[LinkKind, int | None], set[int]] = {}
        for link in links:
            tied_ids.setdefault((link.kind, link.other_id), set()).add(link.item_id)
        order = {item.id: place for place, item in enumerate(items)}
        self._tied = {key: [items[place] for place in sorted(order[number] for number in numbers if number in order)]
                      for key, numbers in tied_ids.items()}

    def tied(self, subject: Item) -> list[Item]:
        """The rows that stand under `subject` by a line and not by `parent_id`: the rows tied by a theme line to a theme, and the projects and the lower
        milestones tied by a milestone line to a milestone, in the order of the rows of the book."""
        kind = _TIE_KINDS.get(subject.level)
        return [] if kind is None else self._tied.get((kind, subject.id), [])

    def under(self, subject: Item) -> list[Item]:
        """Every row under `subject` (not `subject` itself), parents before their children, each once."""
        found: list[Item] = []
        seen: set[int] = {subject.id or 0}
        pending = deque([*self.children.get(subject.id or 0, []), *self.tied(subject)])
        while pending:
            row = pending.popleft()
            if row.id in seen:
                continue
            seen.add(row.id or 0)
            found.append(row)
            pending.extend(self.children.get(row.id or 0, []))
            pending.extend(self.tied(row))
        return found
