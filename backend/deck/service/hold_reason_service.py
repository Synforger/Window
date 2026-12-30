"""The judgements of `rules/hold_reason.py` and `rules/question_place.py` on a write of a row or of a line, inside the transaction of that write: the record says
whether the operator asked for the row, and the machine's configuration which labels mark rows asked in one question. Keeps the reason a `depends` line carries.
Called by `service/item_service.py` and `service/link_service.py`.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from backend._common import config as _config
from backend.deck.item import Item
from backend.deck.refused import Refused
from backend.deck.rules import change_events
from backend.deck.rules.approval_line import was_asked_by_operator
from backend.deck.rules.dates import parse_time
from backend.deck.rules.hold_reason import hold_reason_problems
from backend.deck.rules.prerequisites import is_met
from backend.deck.rules.question_place import question_place_problems
from backend.deck.rules.required_fields import is_blank
from backend.deck.store import event_log, item_rows, label_rows, link_rows
from backend.deck.vocabulary import LinkKind
from backend.deck.writer import Writer

#: The row a `depends` line points to, as the number of a row or the name of another Deck file.
Needed = tuple[int | None, str | None]


def lines_of(connection: sqlite3.Connection, item_id: int) -> frozenset[Needed]:
    """What the row depends on now. Read before a write draws lines, so that the judgement knows which ones the write drew."""
    return frozenset((link.other_id, link.external_db) for link in link_rows.list_of_item(connection, item_id)
                     if link.kind is LinkKind.DEPENDS and link.item_id == item_id)


def check_within(connection: sqlite3.Connection, writer: Writer, before: Item | None, after: Item, given: Any, *, now: str,
                 lines_before: frozenset[Needed], asks_for_lines: bool = True) -> None:
    """Raise `Refused` when the write that made `after` out of `before` (`None` for a row that is made) has to say why the row is held and does not, or would
    have it wait for an answer of the operator's that no question of its own asks. `given` is the reason the write carries (None when it names none); `now` is the
    time of the write, whose day on this machine is the today the days of the row are compared with; `lines_before` is `lines_of` the row before the write.
    `asks_for_lines` is False for a line that was drawn to a row made in the same write for this one, which needs no reason. Asked once the lines of the write
    are in the record."""
    written = parse_time(now)
    assert written is not None
    today = written.astimezone().date()
    item_id = after.id or 0
    lines = lines_of(connection, item_id)
    rows = {line: item_rows.get(connection, line[0]) if line[0] is not None else None for line in lines}
    needed = list(rows.values())
    drawn = [row for line, row in rows.items() if line not in lines_before]
    asked = was_asked_by_operator(event_log.read(connection, item_id))
    words = given if isinstance(given, str) else None
    asked_together = not set(label_rows.names_of(connection, item_id)).isdisjoint(_config.DECK_SHARED_QUESTION_LABELS)
    problems = question_place_problems(before, after, writer=writer, asked_by_operator=asked, given=words, today=today,
                                       asked_together=asked_together, needed=needed, drawn=drawn)
    waits_on_new_line = asks_for_lines and any(row is not None and not is_met(row) and not row.is_operators_task for row in drawn)
    problems = problems or hold_reason_problems(before, after, writer=writer, asked_by_operator=asked, given=words, today=today,
                                                waits_on_new_line=waits_on_new_line)
    if problems:
        raise Refused(problems)


def check_line_within(connection: sqlite3.Connection, now: str, writer: Writer, item_id: int, reason: str | None, *,
                      lines_before: frozenset[Needed]) -> None:
    """`check_within` for a write that only draws a `depends` line from the row, and keep the reason it carries in the row, with the line of the record a
    change of the field has."""
    before = item_rows.get(connection, item_id)
    assert before is not None
    after = before if is_blank(reason) else before.with_changes(hold_reason=reason)
    check_within(connection, writer, before, after, reason, now=now, lines_before=lines_before)
    if after == before:
        return
    after = after.with_changes(updated_at=now)
    item_rows.replace(connection, after, answered_by=writer.id)
    for kind, details in change_events.field_events(before, after, frozenset({"hold_reason"})):
        event_log.append(connection, item_id, now, writer, kind, details)
