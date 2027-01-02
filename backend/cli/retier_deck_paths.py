"""Where the paths a Deck row holds lie after `cpc retier` moved the tiers: the folder the row writes in (`work_path`) and what the operator opens
from it (`look_at`). Pure; called by `retier_deck.py`.

A `work_path` is written from the folder of the agent whose tier holds the row (`deck/doors/work_door.py`), so it moves only for a row of the agent that
moves, and by the path itself: a row may write in the folder of another tier of its agent. A `look_at` entry holds a path from the home folder or the
root, so it moves whoever holds the row. A web address stays.
"""

from __future__ import annotations

import json
from pathlib import Path

from backend.cli.retier_map import RetierMap
from backend.deck.doors.tier_id import split_tier_id
from backend.deck.rules.look_at import split_entry


def moved_work_path(work_path: object, holder: object, retier_map: RetierMap, agents: set[str]) -> str | None:
    """Where the folder of a row held by the tier id `holder` lies after the move; None when it stays (no folder, a holder that is no tier of
    `agents`, or a path no old head fits)."""
    parts = split_tier_id(holder) if isinstance(holder, str) else None
    if parts is None or parts[0] not in agents or not isinstance(work_path, str):
        return None
    return retier_map.moved(work_path)


def moved_look_at(kept: object, retier_map: RetierMap, agent_folder: Path) -> str | None:
    """The column `look_at` (`kept`, a JSON list) with each path below `agent_folder` that moves written anew; None when none does."""
    entries = json.loads(kept) if isinstance(kept, str) and kept else []
    moved = [_moved_entry(entry, retier_map, agent_folder) for entry in entries]
    return None if moved == entries else json.dumps(moved, ensure_ascii=False)


def _moved_entry(entry: str, retier_map: RetierMap, agent_folder: Path) -> str:
    parts = split_entry(entry)
    if parts is None:
        return entry
    target = parts[1]
    for head in _ways_to_write(agent_folder):
        moved = retier_map.moved(target[len(head):]) if target.startswith(head) else None
        if moved is not None:
            return entry.rstrip()[:-len(target)] + head + moved
    return entry


def _ways_to_write(folder: Path) -> list[str]:
    """`folder` as the head of a path: from the root, and from the home folder when it is below it."""
    home = Path.home().resolve()
    return [f"{folder}/", *([f"~/{folder.relative_to(home)}/"] if folder.is_relative_to(home) else [])]
