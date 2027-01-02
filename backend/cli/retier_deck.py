"""What changes in the Deck books `cpc retier` moves to new tiers. Reads them and writes nothing; called by `retier_plan.py`.

A book is a SQLite file the declaration files name (`deck/store/book_declarations.py`). The fields that hold a tier are the
tier ids (`<agent id>:<tier>`, `deck/doors/tier_id.py`):

- `items.owner`, `items.assignee` and `items.reviewer`: the rows of the agent whose tier moves
- `pending_notices.to_party`: the notices owed and not yet delivered or given up (= a tier id, or a tab id that stays)
- `proposals.tier`: the bundles of proposals, which a tier finds by its id
- the key of the standing rows, which is made from the tab name of the tier
  (`retier_deck_standing.py`: also where an old pair of standing rows is folded into the pair the new tier made)

Two fields of a row hold paths below the folders that move (`retier_deck_paths.py`): `items.work_path` and `items.look_at`.

The record (`events`) is only ever added to, and a row's words (title, description, the text of a request, an answer) are
the people's; both stay as they were written (a standing row's title does not hold the tab name, so only its key moves). A row
of another agent, a row held by the operator or by a person's name, and a tier no old head fits stay too.

Like `retier_stores.py` this file loads no state of the backend: it reads the declaration files and the books themselves.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from backend.cli.retier_changes import FileChange
from backend.cli.retier_deck_paths import moved_look_at, moved_work_path
from backend.cli.retier_deck_standing import StandingRow, standing_changes
from backend.cli.retier_map import RetierMap
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors.tier_id import make_tier_id, split_tier_id, standing_name
from backend.deck.store.book_declarations import default_declaration_folder, read_declarations
from backend.deck.vocabulary import Level

#: The columns of `items` that hold a tier id
TIER_COLUMNS = ("owner", "assignee", "reviewer")
#: The columns of `items` that hold paths below the agent's folder
PATH_COLUMNS = ("work_path", "look_at")
#: How long the read of a book waits for a lock another process holds
BUSY_TIMEOUT_SEC = 5.0


@dataclass
class DeckPlan:
    """What the Deck books need: the changes (one for each book), how many rows get a new owner, assignee or key, how many
    get a new `work_path` and a new `look_at`, how many owed notices get a new address and bundles of proposals a new tier,
    and the standing rows folded, one line each (`<book> #<old id> → #<id it went into>`)."""

    changes: list[FileChange] = field(default_factory=list)
    row_count: int = 0
    work_path_count: int = 0
    look_at_count: int = 0
    notice_count: int = 0
    proposal_count: int = 0
    folds: list[str] = field(default_factory=list)


@dataclass
class _BookMoves:
    """The updates one book needs, and how many of its rows, paths, owed notices and bundles they change. `folds` are the
    standing rows folded (old id, the id it went into)."""

    statements: list[tuple[str, tuple[object, ...]]]
    folds: list[tuple[int, int]]
    row_count: int = 0
    work_path_count: int = 0
    look_at_count: int = 0
    notice_count: int = 0
    proposal_count: int = 0


def declared_books(settings: dict) -> list[BookDeclaration]:
    """The books the declaration files name, in the folder the configuration's `deck_books_dir` gives (else the default)."""
    configured = settings.get("deck_books_dir")
    if isinstance(configured, str) and configured.strip():
        folder = Path(configured).expanduser()
    else:
        folder = default_declaration_folder()
        if folder is None:
            return []
    return list(read_declarations(folder).books)


def plan(agent_folder: Path, retier_map: RetierMap, agents: set[str], declared: list[BookDeclaration], tiers: Iterable[str]) -> DeckPlan:
    """The plan for the `declared` books that exist, one change for each file. `agents` are those of `agent_folder`. `tiers`
    are the tiers the state names, from which the old tab names of the standing rows are made (the old heads of the map are
    added)."""
    result = DeckPlan()
    renames = standing_renames(retier_map, agents, {*tiers, *retier_map.old_heads})
    seen: set[Path] = set()
    for book in declared:
        file = book.database_file
        if not file.is_file() or file.resolve() in seen:
            continue
        seen.add(file.resolve())
        moves = _moves_of(file, agent_folder, retier_map, agents, renames)
        if moves.statements:
            result.changes.append(FileChange(file, f"deck/{book.name}.sqlite", statements=tuple(moves.statements)))
            result.row_count += moves.row_count
            result.work_path_count += moves.work_path_count
            result.look_at_count += moves.look_at_count
            result.notice_count += moves.notice_count
            result.proposal_count += moves.proposal_count
            result.folds += [f"{book.name} #{old} → #{new}" for old, new in moves.folds]
    return result


def moved_party(value: str, retier_map: RetierMap, agents: set[str]) -> str | None:
    """The tier id `value` moves to, or None when it is not a tier id of one of the `agents` or no old head fits its tier."""
    parts = split_tier_id(value)
    if parts is None or parts[0] not in agents:
        return None
    tier = retier_map.moved(parts[1])
    return None if tier is None else make_tier_id(parts[0], tier)


def standing_renames(retier_map: RetierMap, agents: set[str], tiers: Iterable[str]) -> dict[str, str]:
    """The tab names of the standing rows that change: the old name → the new one, for each tier of each agent that moves."""
    renames: dict[str, str] = {}
    for agent_id in agents:
        for tier in tiers:
            moved = retier_map.moved(tier)
            if moved is None:
                continue
            old, new = standing_name(make_tier_id(agent_id, tier)), standing_name(make_tier_id(agent_id, moved))
            if old != new:
                renames[old] = new
    return renames


def _moves_of(file: Path, agent_folder: Path, retier_map: RetierMap, agents: set[str], renames: dict[str, str]) -> _BookMoves:
    """What one book needs. Raises `sqlite3.Error` when it cannot be read."""
    with closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True, timeout=BUSY_TIMEOUT_SEC)) as connection:
        connection.row_factory = sqlite3.Row
        item_rows = [dict(row) for row in connection.execute(
            f"SELECT id, parent_id, position, permanent_key, level, {', '.join(_present(connection, 'items', TIER_COLUMNS + PATH_COLUMNS))} FROM items")]
        notice_rows = connection.execute(
            "SELECT id, to_party FROM pending_notices WHERE delivered_at IS NULL AND gave_up_at IS NULL").fetchall()
        proposal_rows = connection.execute("SELECT id, tier FROM proposals").fetchall() if _present(connection, "proposals", ("tier",)) else []
    standing = standing_changes([StandingRow(row["id"], row["parent_id"], row["position"], row["permanent_key"]) for row in item_rows], renames)
    moves = _BookMoves(list(standing.statements), standing.folds)
    moved_rows = set(standing.rekeyed)
    for row in item_rows:
        if row["id"] in standing.removed:
            continue
        for column in TIER_COLUMNS:
            moved = _moved_value(row.get(column), retier_map, agents)
            if moved is not None:
                moves.statements.append((f"UPDATE items SET {column} = ? WHERE id = ?", (moved, row["id"])))
                moved_rows.add(row["id"])
        holder = row.get("assignee") if row["level"] == Level.TASK else row.get("owner")
        work_path = moved_work_path(row.get("work_path"), holder, retier_map, agents)
        if work_path is not None:
            moves.statements.append(("UPDATE items SET work_path = ? WHERE id = ?", (work_path, row["id"])))
            moves.work_path_count += 1
        look_at = moved_look_at(row.get("look_at"), retier_map, agent_folder)
        if look_at is not None:
            moves.statements.append(("UPDATE items SET look_at = ? WHERE id = ?", (look_at, row["id"])))
            moves.look_at_count += 1
    moves.row_count = len(moved_rows)
    for notice in notice_rows:
        moved = _moved_value(notice["to_party"], retier_map, agents)
        if moved is not None:
            moves.statements.append(("UPDATE pending_notices SET to_party = ? WHERE id = ?", (moved, notice["id"])))
            moves.notice_count += 1
    for proposal in proposal_rows:
        moved = _moved_value(proposal["tier"], retier_map, agents)
        if moved is not None:
            moves.statements.append(("UPDATE proposals SET tier = ? WHERE id = ?", (moved, proposal["id"])))
            moves.proposal_count += 1
    return moves


def _present(connection: sqlite3.Connection, table: str, columns: Iterable[str]) -> list[str]:
    """Those of `columns` the table has: a book no backend has opened since a column (or the table) was added does not hold it yet."""
    found = {column[1] for column in connection.execute(f"PRAGMA table_info({table})")}
    return [column for column in columns if column in found]


def _moved_value(value: object, retier_map: RetierMap, agents: set[str]) -> str | None:
    """`moved_party` of a value of a column, which may hold nothing."""
    return moved_party(value, retier_map, agents) if isinstance(value, str) else None
