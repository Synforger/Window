"""Keeping the refused presses of the operator's in the record of the rows: one line for each refused entry, in a transaction of its own (the decision that was
refused has written nothing), and the last one of each entry read back for the list of the proposals. Used by `doors/refused_press.py` and `doors/proposal_view.py`.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Callable, Sequence

from backend.deck.item import FIELD_NAMES, Item
from backend.deck.proposal import Proposal, ProposalEntry
from backend.deck.rules.refused_lines import RefusedEntry
from backend.deck.store import event_log, item_rows, proposal_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import EventKind
from backend.deck.writer import Writer


@dataclass(frozen=True, slots=True)
class RefusedPress:
    """What a refused press was about: the proposal, each refused entry with the title of its row, and whether any of them was refused like this for the
    first time since it was last mended."""

    proposal: Proposal
    rows: tuple[tuple[RefusedEntry, str], ...]
    is_new: bool


def _state_of(item: Item, entry: ProposalEntry) -> str:
    """A mark of what the row and the entry hold now: it changes when either is mended."""
    held = [{name: getattr(item, name) for name in FIELD_NAMES}, dict(entry.changes)]
    return hashlib.sha256(json.dumps(held, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def record(database: DeckDatabase, writer: Writer, proposal_id: int, refused: Sequence[RefusedEntry], *,
           line_of: Callable[[RefusedEntry, str], str]) -> RefusedPress | None:
    """Write a line for each entry of `refused` into the record of its row, with the words `line_of(entry, title)`. → what the press was about, None
    when there is no such proposal or none of the entries is there."""
    now = database.stamp()
    with database.transaction() as connection:
        proposal = proposal_rows.get_proposal(connection, proposal_id)
        if proposal is None:
            return None
        rows: list[tuple[RefusedEntry, str]] = []
        is_new = False
        for one in refused:
            item = item_rows.get(connection, one.item_id)
            entry = proposal_rows.get_entry(connection, one.entry_id)
            if item is None or entry is None:
                continue
            said = {"codes": sorted(one.codes), "seen_as": _state_of(item, entry)}
            before = next((event.payload for event in reversed(event_log.read(connection, one.item_id))
                           if event.kind is EventKind.REFUSED and event.payload.get("entry") == one.entry_id), None)
            is_new = is_new or before is None or any(before.get(name) != value for name, value in said.items())
            event_log.append(connection, one.item_id, now, writer, EventKind.REFUSED,
                             {**said, "proposal": proposal.name, "entry": one.entry_id, "why": line_of(one, item.title)})
            rows.append((one, item.title))
    return RefusedPress(proposal, tuple(rows), is_new) if rows else None


def last_refusals(database: DeckDatabase, item_ids: set[int]) -> dict[tuple[int, int], dict[str, str]]:
    """The last refused press of each entry of the rows `item_ids`: `{(row, entry): {at, why}}`."""
    if not item_ids:
        return {}
    with database.reading() as connection:
        return {(event.item_id, event.payload["entry"]): {"at": event.at, "why": event.payload["why"]}
                for item_id in item_ids for event in event_log.read(connection, item_id) if event.kind is EventKind.REFUSED}
