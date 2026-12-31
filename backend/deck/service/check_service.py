"""The look this machine's backend takes every ten minutes (`check_loop.py`) at the rows of one book: the tasks whose `done_check` holds (`rules/check_targets.py`
says which are looked at) are closed as done with a one-line proof, by Deck's own writer (`CHECK_WRITER`), and the tasks of the operator's still open the day after their
due are marked as asked (`rules/request_recheck.py`). It decides and writes the book; whom to tell is returned, and the mouth that took the look tells them
(`doors/check_door.py`). The look at the machines is `look`, a parameter, so that a test names what a machine says; what another machine is asked is listed by
`peer_questions`, so that it is asked with no book held. Used by `doors/check_door.py`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Iterator

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.notice import Notice
from backend.deck.refused import Refused
from backend.deck.rules import done_check_rules
from backend.deck.rules.check_targets import holder_notices, is_looked_at, was_closed_by_this_check
from backend.deck.rules.done_check_rules import PEER_HAS_COMMIT, DoneCheck, Verdict
from backend.deck.rules.prerequisites import rows_held_by_lines
from backend.deck.rules.request_recheck import RECHECK_KEY, Creator, creator_of, recheck_day, recheck_is_owed
from backend.deck.service import item_service, read_service
from backend.deck.service.change_result import ChangeResult
from backend.deck.store import event_log, item_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import CLOSED_STATES, EventKind, NoticeKind, State
from backend.deck.writer import CHECK_WRITER

logger = logging.getLogger(__name__)

Look = Callable[[DoneCheck], Verdict]


@dataclass(frozen=True, slots=True)
class MakerNotice:
    """What one look owes the tabs for one row: `item_id` the row, and `kind` and `detail` of the notice to its maker. `creator` is who made a task of the operator's
    (the mouth finds the tab: the tab that made it, else the tab that holds its tier), None when no maker is told (a task a tier holds: its notice is in `others`).
    `others` are the notices whose address is already known: the ones the close itself made (a row that waited for this one) and the one to the tier that held it."""

    kind: NoticeKind
    item_id: int
    detail: str
    creator: Creator | None
    others: tuple[Notice, ...] = ()


def peer_questions(database: DeckDatabase) -> set[DoneCheck]:
    """What the open rows of the book ask another machine now, each question once."""
    return {check for _, check, _ in _rows_to_look_at(database, report=False) if check.kind == PEER_HAS_COMMIT}


def close_met_tasks(database: DeckDatabase, look: Look, *, at: str | None = None) -> list[MakerNotice]:
    """Close, as done, each task whose `done_check` holds. A check that is not met, or could not be looked at, leaves the task open (the look is
    tried again at the next pass). → the notices of each task closed."""
    told: list[MakerNotice] = []
    for item, check, record in _rows_to_look_at(database):
        verdict = look(check)
        if not verdict.met:
            logger.info("deck check: row %s not met: %s", item.id, verdict.detail)
            continue
        closed = _close(database, item, check, verdict, at)
        if closed is None:
            continue
        proof, result = closed
        if item.is_operators_task:
            creator = creator_of(item, record) or Creator(item.counterpart_tab or "")
            told.append(MakerNotice(NoticeKind.CHECKED, item.id or 0, proof, creator, result.notices))
        else:
            told.append(MakerNotice(NoticeKind.CHECKED, item.id or 0, proof, None, holder_notices(item, proof, result.notices)))
    return told


def _rows_to_look_at(database: DeckDatabase, *, report: bool = True) -> Iterator[tuple[Item, DoneCheck, list[Event]]]:
    """Each row whose check is to be looked at now, with the check and the record of the row. With `report`, a line that is not a check any more is logged."""
    items = [item for item in read_service.list_items(database) if item.done_check is not None]
    if not items:
        return
    events = _events_by_row(database)
    # a line to another Deck file names no row that can be looked at, so it does not keep a row from being closed (as for the move itself)
    lines = [link for link in read_service.list_links(database) if link.other_id is not None]
    held = rows_held_by_lines(lines, {item.id: item for item in read_service.list_for_waits(database)})
    for item in items:
        check = done_check_rules.parse_check(item.done_check or "")
        if isinstance(check, str):
            if report and item.state not in CLOSED_STATES:
                logger.warning("deck check: row %s has a done_check that is not a check (%s)", item.id, check)
            continue
        record = events.get(item.id or 0, [])
        if is_looked_at(item, check) and item.id not in held and not was_closed_by_this_check(record):
            yield item, check, record


def mark_owed_rechecks(database: DeckDatabase, *, at: str | None = None) -> list[MakerNotice]:
    """Put the question "is it still needed" for each open task that is past its due day and was not asked for that day: the mark goes into the record of the
    row first, in one write with the check that it was not put by another look, then the notice is returned. A task made by the operator themselves, or whose maker the record
    does not say, is not asked. → the notice of each question put."""
    events = _events_by_row(database)
    today = database.today()
    told: list[MakerNotice] = []
    for item in read_service.list_items(database):
        record = events.get(item.id or 0, ())
        if not recheck_is_owed(item, record, today):
            continue
        creator = creator_of(item, record)
        day = recheck_day(item)
        if creator is None or day is None or not _put_mark(database, item, day, at):
            continue
        told.append(MakerNotice(NoticeKind.RECHECK, item.id or 0, day, creator))
    return told


def _close(database: DeckDatabase, item: Item, check: DoneCheck, verdict: Verdict, at: str | None) -> tuple[str, ChangeResult] | None:
    """Write the proof, take the wait off the row and move it to done, in one transaction. → the proof and what the move tells; None when the row changed since it
    was looked at, or the close is refused."""
    now = database.stamp(at)
    proof = done_check_rules.proof_line(check, verdict, now)
    try:
        with database.transaction() as connection:
            fresh = item_rows.get(connection, item.id or 0)
            if fresh is None or fresh.done_check != item.done_check or not is_looked_at(fresh, check):
                return None
            item_service.update_within(connection, now, CHECK_WRITER, item.id or 0,
                                       {"done_evidence": proof, "waiting_on": None, "wait_condition": None, "next_check": None})
            result = item_service.move_within(connection, now, CHECK_WRITER, item.id or 0, State.DONE)
    except Refused as refused:
        logger.warning("deck check: row %s met its check but the close was refused: %s", item.id, "; ".join(refused.said()))
        return None
    return proof, result


def _put_mark(database: DeckDatabase, item: Item, day: str, at: str | None) -> bool:
    """Write the line that says the question was put for `day`, unless the record already has it (a look that came in between). → whether it was written."""
    now = database.stamp(at)
    with database.transaction() as connection:
        if any(event.kind is EventKind.NOTED and event.payload.get(RECHECK_KEY) == day for event in event_log.read(connection, item.id)):
            return False
        event_log.append(connection, item.id or 0, now, CHECK_WRITER, EventKind.NOTED, {RECHECK_KEY: day})
    return True


def _events_by_row(database: DeckDatabase) -> dict[int, list]:
    found: dict[int, list] = {}
    for event in read_service.events_of(database):
        found.setdefault(event.item_id, []).append(event)
    return found
