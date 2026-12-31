"""Whom a write tells: the tab whose row was blocked once the last thing it waited for is done or cancelled, the tab that holds a question
of the operator's once the operator answers, and the tab of the tier a row was given to. Pure: it names the tab, the mouth sends.
Also the mark an `unblocked` of a wait Deck took off carries in its detail. Used by `service/item_service.py`, `service/link_service.py`,
`service/wait_release_service.py`, `service/run_service.py` and `doors/notice_sender.py`.
"""
from __future__ import annotations

from typing import Mapping, Sequence

from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.rules.prerequisites import holds_back
from backend.deck.rules.required_fields import is_blank
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, Level, LinkKind, NoticeKind
from backend.deck.notice import NOTE_BREAK, Notice
from backend.deck.writer import Writer


# The end of the detail of an `unblocked` whose wait Deck took off, before the start mark of a run: the row the operator answered follows it, when one
# was. It crosses to the other machine with the detail.
_RELEASED_MARK = "\x1ewait_released"


def with_release(notice: Notice, answered: int | None) -> Notice:
    """`notice` saying that Deck took the wait off its row; `answered` is the row whose answer is to be read before the work begins."""
    return Notice(notice.kind, notice.to, notice.item_id, f"{notice.detail}{_RELEASED_MARK}{'' if answered is None else f':{answered}'}")


def is_release(notice: Notice) -> bool:
    return _RELEASED_MARK in notice.detail


def release_of(notice: Notice) -> tuple[Notice, bool, int | None]:
    """`notice` without the mark, whether it had one, and the row whose answer is to be read (None when there is none)."""
    detail, found, rest = notice.detail.partition(_RELEASED_MARK)
    answered = rest.removeprefix(":")
    return Notice(notice.kind, notice.to, notice.item_id, detail), bool(found), int(answered) if answered.isdigit() else None


def dependents_of(closed_id: int, links: Sequence[Link], items_by_id: Mapping[int, Item]) -> list[Item]:
    """The open rows that needed `closed_id` first."""
    waiting = [items_by_id.get(link.item_id) for link in links if link.kind is LinkKind.DEPENDS and link.other_id == closed_id]
    return [item for item in waiting if item is not None and item.state not in CLOSED_STATES]


def unblocked_notices(closed: Item, links: Sequence[Link], items_by_id: Mapping[int, Item]) -> list[Notice]:
    """A notice for each open row that waited for `closed` (done or cancelled) and waits for nothing else now. `items_by_id` holds the rows as
    they are after `closed` was closed."""
    found = [unblocked_notice(dependent, links, items_by_id, closed.title) for dependent in dependents_of(closed.id or 0, links, items_by_id)]
    return [notice for notice in found if notice is not None]


def unblocked_notice(item: Item, links: Sequence[Link], items_by_id: Mapping[int, Item], detail: str) -> Notice | None:
    """The notice to the tab that holds `item` (the owner of a project, the assignee of a task) when `item` is open and waits for nothing (None when it
    still waits, is closed, or is held by the operator or nobody)."""
    holder = item.owner if item.level is Level.PROJECT else item.assignee
    if item.state in CLOSED_STATES or is_blank(holder) or holder == OPERATOR:
        return None
    if holds_back(item, links, items_by_id):
        return None
    return Notice(NoticeKind.UNBLOCKED, holder or "", item.id or 0, detail)


def did_notice(before: Item, after: Item, writer: Writer) -> Notice | None:
    """The notice to the tab that made a task of the operator's when they closed it (pressed "did it"): its `counterpart_tab`, naming the task and
    carrying the operator's sentence after `NOTE_BREAK` when they wrote one. None when anyone else closed it (a tab that closed it knows) or no tab
    can be named."""
    if not writer.is_human or not before.is_operators_task or is_blank(after.counterpart_tab):
        return None
    note = (after.done_evidence or "").strip()
    return Notice(NoticeKind.DID, after.counterpart_tab or "", after.id or 0, f"{after.title}{NOTE_BREAK}{note}" if note else after.title)


def assigned_notice(before: Item | None, after: Item, writer: Writer) -> Notice | None:
    """The notice to the tier that was given `after` (made with an assignee, or changed to one): None when the assignee did not
    change, is nobody or the operator, or is the writer's own tier (it knows). `before` is `None` for a row being made."""
    if is_blank(after.assignee) or after.assignee == OPERATOR or after.assignee == writer.tier:
        return None
    if before is not None and before.assignee == after.assignee:
        return None
    return Notice(NoticeKind.ASSIGNED, after.assignee or "", after.id or 0, after.title)
