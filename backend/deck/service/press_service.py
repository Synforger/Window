"""The operator's press of run: what `run_service.press` puts into the run, a row put away for `someday` or still provisional brought to todo first (a provisional one
the way a decision confirms it). It stands apart from `run_service` because it writes through the services of the rows and the proposals, which write through the
run themselves. Called by `doors/run_door.py`.
"""
from __future__ import annotations

import sqlite3
from typing import Sequence

from backend.deck.notice import Notice
from backend.deck.service import item_service, proposal_service, run_service
from backend.deck.store import item_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import State
from backend.deck.writer import Writer


def press(database: DeckDatabase, writer: Writer, item_ids: Sequence[int], at_work: run_service.AtWork) -> run_service.PutIn:
    """`run_service.press`, with the rows put away or provisional brought in."""
    return run_service.press(database, writer, item_ids, _bring_in, at_work)


def _bring_in(connection: sqlite3.Connection, now: str, writer: Writer, item_id: int) -> list[Notice]:
    told: list[Notice] = []
    if _state_of(connection, item_id) is State.PROVISIONAL:
        told += proposal_service.confirm_row_within(connection, now, writer, item_id)
    if _state_of(connection, item_id) is State.SOMEDAY:
        told += item_service.move_within(connection, now, writer, item_id, State.TODO).notices
    return told


def _state_of(connection: sqlite3.Connection, item_id: int) -> State | None:
    item = item_rows.get(connection, item_id)
    return item.state if item is not None else None
