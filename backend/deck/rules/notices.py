"""Whom a write tells: the tab whose row was blocked once the last thing it waited for is done or cancelled, the tab that holds a question
of the operator's once the operator answers, the tab of the tier a row was given to, and the holder of a row another tier wrote work on. Pure: it names the tab, the mouth sends.
Also the marks an `unblocked` carries in its detail, and the one message that the rows freed together are said in. Used by `service/item_service.py`, `service/link_service.py`,
`service/wait_release_service.py`, `service/run_service.py`, `service/closed_words_service.py`, `doors/closed_words_door.py`, `doors/work_door.py`,
`doors/logged_door.py`, `doors/slip_watch_door.py` and `doors/notice_sender.py`.
"""
from __future__ import annotations

from typing import Mapping, Sequence

from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.rules import run_state
from backend.deck.rules.prerequisites import holds_back
from backend.deck.rules.required_fields import is_blank
from backend.deck.rules.thresholds import CLOSED_WORDS_MAX
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, Level, LinkKind, NoticeKind
from backend.deck.notice import NOTE_BREAK, Notice
from backend.deck.writer import Writer


# What keeps the marks at the end of the detail of an `unblocked`, before the start mark of a run: whether Deck took the wait off its row, and the row
# whose answer is to be read before the work begins. They cross to the other machine with the detail.
_MARKS = "\x1e"
_RELEASED = "wait_released"


def with_marks(notice: Notice, *, released: bool, answered: int | None) -> Notice:
    """`notice` saying that Deck took the wait off its row (`released`), and which row's answer is to be read first (`answered`)."""
    if not released and answered is None:
        return notice
    marks = f"{_RELEASED if released else ''}:{'' if answered is None else answered}"
    return Notice(notice.kind, notice.to, notice.item_id, f"{notice.detail}{_MARKS}{marks}")


def is_release(notice: Notice) -> bool:
    return release_of(notice)[1]


def release_of(notice: Notice) -> tuple[Notice, bool, int | None]:
    """`notice` without the marks, whether Deck took the wait off, and the row whose answer is to be read (None when there is none)."""
    detail, _, marks = notice.detail.partition(_MARKS)
    released, _, answered = marks.partition(":")
    return Notice(notice.kind, notice.to, notice.item_id, detail), released == _RELEASED, int(answered) if answered.isdigit() else None


# The end of the detail of an `unblocked` that names several rows at once, and what keeps apart the parts of the detail of a `run_start` of rows freed
# together (`freed_together`).
_TOGETHER = "\x1etogether"


def freed_together(notices: Sequence[Notice], starting: Sequence[bool]) -> Notice:
    """The one message for the `unblocked` notices one write owes a tier: `starting` says of each whether it tells its holder to start. When any does it
    is a `run_start` of those rows, which also names the rest and says whether a wait was taken off; else one `unblocked` of all of them."""
    started = [notice.item_id for notice, starts in zip(notices, starting) if starts]
    back = [notice.item_id for notice, starts in zip(notices, starting) if not starts]
    released = "1" if any(is_release(notice) for notice in notices) else ""
    answered = [number for notice, starts in zip(notices, starting) if starts and (number := release_of(notice)[2]) is not None]
    to = notices[0].to
    parts = _MARKS.join((run_state.numbers_detail(started), run_state.numbers_detail(back), released,
                         run_state.numbers_detail(list(dict.fromkeys(answered)))))
    if started:
        return Notice(NoticeKind.RUN_START, to, started[0], parts)
    return Notice(NoticeKind.UNBLOCKED, to, back[0], f"{parts}{_TOGETHER}")


def together_of(notice: Notice) -> tuple[list[int], list[int], bool, list[int]] | None:
    """The rows to start, the rows only told, whether a wait was taken off and the rows whose answers are to be read, of a notice `freed_together` made;
    None for any other."""
    grouped = notice.kind is NoticeKind.UNBLOCKED and notice.detail.endswith(_TOGETHER)
    if not grouped and not (notice.kind is NoticeKind.RUN_START and _MARKS in notice.detail):
        return None
    started, back, released, answered = notice.detail.removesuffix(_TOGETHER).split(_MARKS)
    return run_state.numbers_of(started), run_state.numbers_of(back), bool(released), run_state.numbers_of(answered)


def waited_by(notice: Notice) -> tuple[list[int], bool]:
    """The rows whose wait `notice` says has ended, and whether Deck took a wait off (of one of them); none for a notice of anything else."""
    if (together := together_of(notice)) is not None:
        started, back, released, _ = together
        return [*started, *back], released
    if notice.kind is not NoticeKind.UNBLOCKED:
        return [], False
    return [notice.item_id], release_of(run_state.without_start_mark(notice))[1]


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


def logged_notice(to: str, item_id: int, writer: str, what: str) -> Notice:
    """The notice to `to`, who holds the row `item_id`, that `writer` (a tier id) wrote an entry of work on it: the writer and the head of the first
    line of what happened."""
    first = next((line.strip() for line in what.splitlines() if line.strip()), "")
    return Notice(NoticeKind.LOGGED, to, item_id, f"{writer}{NOTE_BREAK}{first[:CLOSED_WORDS_MAX]}")


def logged_of(notice: Notice) -> tuple[str, str]:
    """`(writer, first line)` of a `logged` notice; the line is empty when it is not to be said."""
    writer, _, words = notice.detail.partition(NOTE_BREAK)
    return writer, words


def logged_as(notice: Notice, writer: str, words: str) -> Notice:
    """The `logged` notice saying `writer` and `words` (an empty `words` is not said)."""
    return Notice(notice.kind, notice.to, notice.item_id, f"{writer}{NOTE_BREAK}{words}" if words else writer)


# The end of the detail of a `slipping` that is about no row. The table holds a row for every notice, so such a one hangs on a row it says nothing of:
# neither its message nor the record of that row may name the other. It crosses to the other machine with the detail.
_NO_ROW = "\x1eno_row"


def slipping_notice(to: str, item_id: int, words: str, *, about_row: bool) -> Notice:
    """The notice of the watch for a stall to the tier `to`, kept on the row `item_id`: `about_row` says whether the words are about that row."""
    return Notice(NoticeKind.SLIPPING, to, item_id, words if about_row else f"{words}{_NO_ROW}")


def is_about_no_row(notice: Notice) -> bool:
    return notice.kind is NoticeKind.SLIPPING and notice.detail.endswith(_NO_ROW)


def slipping_words(notice: Notice) -> str:
    return notice.detail.removesuffix(_NO_ROW)
