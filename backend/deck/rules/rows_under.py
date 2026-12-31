"""The rows that stand under a row: its descendants by the tree and by the lines of `LinkKind.THEME` (a theme, a project or a milestone sits under every theme it is tied to), and for a
milestone the projects under it by `parent_id` and the projects and the lower milestones tied to it by a line (`LinkKind.MILESTONE`) with everything under them. A row that stands
under a row twice is one row. For one subject: a pass over many of them lays the book out once (`rules/row_tree.py`). Pure. Used by `rules/situation.py`,
`rules/theme_counts.py`, `rules/milestone_members.py` and `service/read_service.py`.
"""
from __future__ import annotations

from typing import Sequence

from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.rules.row_tree import RowTree


def rows_under(subject: Item, items: Sequence[Item], links: Sequence[Link] = ()) -> list[Item]:
    """Every row under `subject` (not `subject` itself), parents before their children, each once. Under a milestone: its tied projects and lower milestones and all under them;
    under a theme: what sits under it by `parent_id` and what is tied to it by a theme line, and all under them."""
    return RowTree(items, links).under(subject)
