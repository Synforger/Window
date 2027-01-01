"""The writing of a row, kept in a folder of the agent that holds it: make the folder of a project or a task and its `log.md` (`open_work`), add an
entry to the `log.md` (`add_log`, `note_done`) and read the entries (`read_log`). The folder is `work/<number>-<short name>/` of the tier that holds the
row (the task's assignee, the project's owner), or inside the folder of its project when the project has one of the same agent, and its path is kept in
the row (`work_path`, from the agent's folder). Only the tier that holds the row (`not_your_row` for another) makes the folder or writes its `log.md`, and it can give it another short name
(`open_work` with a name for a row that has one: the folder is moved, with the folders inside it, and the paths are written again). The work written on a row while it had no folder (lines of its record) is written into the `log.md` when the folder is made. A tab of another tier (a guest, `rules/guest_log.py`) adds its entry to the record of an open row alone, and the holder is told. Called by
`routes/deck.py` (the writes) and `routes/deck_operator.py` (the read for the sheet).

When the call was carried from the other machine (`deck/relay/relay_take.py`), what is written in a folder is not written here: it is written down as ops (`deck/relay/folder_ops.py`) for
the machine of the tab to do in its own folders, and the folder of a tier is not looked for here; the writes of the row (its `work_path`, the line of its record) are made as always.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors import notice_sender
from backend.deck.doors.tier_folders import TierFolders, folders_of_tier
from backend.deck.relay.folder_ops import RecordedFolders, RecordingPlace, recorded_folders
from backend.deck.doors.tier_id import split_tier_id
from backend.deck.doors.work_place import WorkPlace
from backend.deck.item import Item
from backend.deck.refused import Refused
from backend.deck.rules import guest_log
from backend.deck.rules.dates import parse_time
from backend.deck.rules.notices import logged_notice
from backend.deck.rules.work_folder import WORK_LEVELS, path_after_move, renamed_path, row_with_folder, short_name, work_path_of
from backend.deck.rules.work_log import LogEntry, done_what, entry_text, question_what
from backend.deck.service import item_service, read_service
from backend.deck.service.change_result import ChangeResult
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import Level
from backend.deck.writer import Writer
from backend.terminal.tier import DEFAULT_TIER

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OpenedWork:
    """The row whose folder it is (with its `work_path`), whether this call made the folder, and the path the folder had when this call moved it."""

    item: Item
    made: bool
    moved_from: str | None = None


def open_work(database: DeckDatabase, declaration: BookDeclaration, writer: Writer, item_id: int, name: str | None) -> OpenedWork:
    """Make the folder of a project or a task, with its `log.md`, and write its path into the row. A row that has one is left as it is, unless `name` is
    given: then its folder is moved to that short name (see `_rename_folder`). Only the tier that holds the row may. Raises `Refused` (`not_found`,
    `work_not_for_level`, `not_your_row`, `work_name_required`, `work_name_invalid`, `work_holder_not_here`, `work_folder_outside`, `work_target_exists`)."""
    rows = {row.id: row for row in read_service.list_items(database)}
    item = rows.get(item_id)
    if item is None:
        raise Refused(["not_found"])
    if item.level not in WORK_LEVELS:
        raise Refused(["work_not_for_level"])
    if not item.work_path:
        return _ensure_folder(database, declaration, writer, item, rows, name)
    _require_holder(item, writer)
    return OpenedWork(item, False) if name is None else _rename_folder(database, declaration, writer, item, rows, name)


def add_log(database: DeckDatabase, declaration: BookDeclaration, writer: Writer, item_id: int, *, what: str, decided: str | None = None,
            next_step: str | None = None, name: str | None = None, at: str | None = None) -> ChangeResult:
    """Write an entry of the work done on a row: always as a line of its record (`item_service.add_log_line`, which the sheet shows as "the work done", newest first), and also in the
    `log.md` of the row's folder when it has one or when `name` is given (the folder is made first). A row that has no folder
    and is given no name makes none: its entries live in the record, so that a row with a title no short name can be made from is not refused. `at` is the time of the entry (the
    record's line and the heading in `log.md`), now when it is not given. → the row, and the notices owed.
    The `log.md` is the holder's (`_holds`). The entry of any other tab goes into the record alone (see `_add_guest_log`)."""
    rows = {row.id: row for row in read_service.list_items(database)}
    item = rows.get(item_id)
    if item is None:
        raise Refused(["not_found"])
    if not _holds(item, writer):
        return _add_guest_log(database, writer, item, what=what, decided=decided, next_step=next_step, name=name, at=at)
    holder = _folder_row_of(item)
    kept = item
    # a row held by a tab that names no tier has no folder that is its holder's: its entry is a line of the record
    has_folder = holder is not None and bool(holder.work_path) and writer.id != _holder_tier(holder)
    if holder is not None and (has_folder or name is not None):
        kept = _ensure_folder(database, declaration, writer, holder, rows, name).item
        _append(database, declaration, kept, what, decided, next_step, at)
    item_service.add_log_line(database, writer, item_id, what=what, decided=decided, next_step=next_step, at=at)
    return ChangeResult(kept)


def _add_guest_log(database: DeckDatabase, writer: Writer, item: Item, *, what: str, decided: str | None, next_step: str | None, name: str | None,
                   at: str | None) -> ChangeResult:
    """The entry of a tab that does not hold the row: a marked line of the record of an open row, what happened only (no decision, no next step, no
    folder), and a notice to the tier that holds the row, or to the tab that made it when no tier does. Raises `Refused` (`closed_to_guests:<party>`,
    `decided_by_holder`, `next_by_holder`, `not_your_row` for a `name`, `missing_field:what`)."""
    told = _note_tier(item) or _maker_of(database, item)
    if problems := guest_log.refusals(item, decided=decided, next_step=next_step, name=name, answer_to=told):
        raise Refused(problems)
    written = item_service.add_log_line(database, writer, item.id or 0, what=what, at=at, guest=True)
    notices = () if told is None else (logged_notice(told, item.id or 0, writer.tier or writer.id, what),)
    return ChangeResult(written, notices, guest=True)


def _maker_of(database: DeckDatabase, item: Item) -> str | None:
    """Whom to tell of a row no tier holds (the operator's, a person's): the tab that made it (`counterpart_tab`, else the record's), its tier when that
    tab is closed; None when no tab made it."""
    made = guest_log.made_by(read_service.events_of(database, item.id))
    tab = item.counterpart_tab or (made[0] if made else None)
    if tab is None or notice_sender.tab_for(tab) is not None:
        return tab
    return (made[1] if made else None) or tab


def note_done(database: DeckDatabase, declaration: BookDeclaration, item_id: int, evidence: str | None) -> bool:
    """When a row is closed: add the entry `済: <the first line of the proof>` to the `log.md` of its folder, only when the row has one. → whether an entry was written. A closing that could not be written down is logged and does not undo the closing."""
    rows = {row.id: row for row in read_service.list_items(database)}
    item = rows.get(item_id)
    try:
        holder = row_with_folder(item) if item is not None else None
        if holder is None or not holder.work_path:
            return False
        _append(database, declaration, holder, done_what(evidence), None, None)
        return True
    except (Refused, OSError) as error:
        logger.warning("deck work: the entry of a closing was not written book=%s item=%s reason=%s", declaration.name, item_id, error)
        return False


def note_answer(database: DeckDatabase, declaration: BookDeclaration, task: Item, question: str, answer: str) -> bool:
    """When the question of a task is answered: add the entry `問い: <question> / 答え: <answer>` to the `log.md` of its folder, only when the task
    has one. → whether an entry was written. An entry that could not be written is logged and does not undo the answer."""
    try:
        if not task.work_path:
            return False
        _append(database, declaration, task, question_what(question, answer), None, None)
        return True
    except (Refused, OSError) as error:
        logger.warning("deck work: the entry of an answer was not written book=%s item=%s reason=%s", declaration.name, task.id, error)
        return False


def read_log(declaration: BookDeclaration, item: Item) -> list[LogEntry]:
    """The entries of the `log.md` of the row's folder, in the order of the file; none for a row with no folder or one whose agent is not here."""
    place = _place_of(declaration, _holder_tier(item))
    return [] if place is None or not item.work_path else place.read(item.work_path)


def _ensure_folder(database: DeckDatabase, declaration: BookDeclaration, writer: Writer, item: Item, rows: dict[int | None, Item],
                   name: str | None) -> OpenedWork:
    if item.work_path:
        return OpenedWork(item, False)
    tier_id = _require_holder(item, writer)
    folders = _folders(tier_id)
    if folders is None:
        raise Refused(["work_holder_not_here"])
    _agent, tier = split_tier_id(tier_id) or ("", "")
    path = work_path_of(tier_folder="" if tier == DEFAULT_TIER else tier, parent_path=_projects_path(item, rows, tier_id), item_id=item.id or 0, name=short_name(name, item.title))
    place = _place(declaration, folders)
    place.make(path)
    _carry_notes(database, place, path, item.id or 0)
    return OpenedWork(item_service.set_work_path(database, writer, item.id or 0, path).item, True)


def _carry_notes(database: DeckDatabase, place: WorkPlace | RecordingPlace, path: str, item_id: int) -> None:
    """Write into the new `log.md` the work already written on the row while it had no folder (the lines of its record), oldest first and in the form of an entry, each with its own time, so that
    it is read in the `log.md` from now on as an entry written there (a guest's entry stays in the record alone). The path is written into the row only after this, so that a failure leaves the row as it was and the call can be made again."""
    for note in reversed(read_service.notes_of(database, item_id)):
        moment = parse_time(note.at)
        if moment is not None and not guest_log.is_guest_line(note):
            place.append(path, entry_text(moment, what=note.payload.get("what", ""), decided=note.payload.get("decided"), next_step=note.payload.get("next")))


def _rename_folder(database: DeckDatabase, declaration: BookDeclaration, writer: Writer, item: Item, rows: dict[int | None, Item], name: str) -> OpenedWork:
    """Give the folder of a row that has one another short name: the folder is moved (with its `log.md` and the folders of the rows written inside it)
    and the path is written again in the row and in each row inside, a line of the record for each. The same name changes nothing. The folder is
    put back when a path cannot be written. Raises `Refused` (`work_name_invalid`, `work_holder_not_here`, `work_target_exists`, `work_folder_outside`)."""
    old = (item.work_path or "").rstrip("/") + "/"
    new = renamed_path(old, item.id or 0, short_name(name, item.title))
    if new == old:
        return OpenedWork(item, False)
    folders = _folders(_require_holder(item, writer))
    if folders is None:
        raise Refused(["work_holder_not_here"])
    place = _place(declaration, folders)
    place.move(old, new)
    renamed = item
    try:
        for row in rows.values():
            moved = path_after_move(row.work_path, old, new) if row.work_path else None
            if moved is not None:
                written = item_service.set_work_path(database, writer, row.id or 0, moved).item
                renamed = written if row.id == item.id else renamed
    except Exception:
        place.move(new, old)
        raise
    return OpenedWork(renamed, False, old)


def _folder_row_of(item: Item) -> Item | None:
    """The row whose folder `item` writes in (`row_with_folder`), or None for a row that has no folder to write in (a goal, a milestone)."""
    try:
        return row_with_folder(item)
    except Refused:
        return None


def _holds(item: Item, writer: Writer) -> bool:
    """Whether `writer` writes on the row as its holder: a tab of the tier that holds it, the tab it names as its holder, or the tab that holds it for the operator (`counterpart_tab`)."""
    return writer.holds(_note_tier(item)) or bool(item.counterpart_tab and writer.id == item.counterpart_tab)


def _note_tier(item: Item) -> str | None:
    """The tier id that holds the row for writing about it: the assignee of a task, the owner of a theme (`Level.GOAL`), a project or a milestone; None when it names none."""
    text = item.assignee if item.level is Level.TASK else item.owner
    return text if text and split_tier_id(text) is not None else None


def _require_holder(item: Item, writer: Writer) -> str:
    """The tier that holds the row, when it is the tier of `writer`. Raises `Refused` (`work_holder_not_here` for a row that names no tier,
    `not_your_row` for a tab of another tier: it would make or move a folder in the work of a tier that is not its own)."""
    tier_id = _holder_tier(item)
    if tier_id is None:
        raise Refused(["work_holder_not_here"])
    if writer.tier != tier_id:
        raise Refused(["not_your_row"])
    return tier_id


def _append(database: DeckDatabase, declaration: BookDeclaration, holder: Item, what: str, decided: str | None, next_step: str | None,
            at: str | None = None) -> None:
    place = _place_of(declaration, _holder_tier(holder))
    moment = parse_time(database.stamp(at))
    if place is None or not holder.work_path or moment is None:
        raise Refused(["work_holder_not_here"])
    place.append(holder.work_path, entry_text(moment, what=what, decided=decided, next_step=next_step))


def _holder_tier(item: Item) -> str | None:
    """The tier id that holds the row: the assignee of a task, the owner of a project; None when it names none (the operator, a person, nobody)."""
    text = item.assignee if item.level is Level.TASK else item.owner
    return text if text and split_tier_id(text) is not None else None


def _projects_path(item: Item, rows: dict[int | None, Item], tier_id: str) -> str | None:
    """The folder of the project above a task, when it has one and its tier is of the same agent (a path is from the folder of one agent)."""
    parent = rows.get(item.parent_id)
    if item.level is not Level.TASK or parent is None or parent.level is not Level.PROJECT or not parent.work_path:
        return None
    holder = _holder_tier(parent)
    same_agent = holder is not None and (split_tier_id(holder) or ("",))[0] == (split_tier_id(tier_id) or ("",))[0]
    return parent.work_path if same_agent else None


def _folders(tier_id: str) -> TierFolders | None:
    """The folders of the tier on this machine; while a carried call is run, a stand-in that only writes the ops down."""
    return recorded_folders(tier_id) or folders_of_tier(tier_id)


def _place_of(declaration: BookDeclaration, tier_id: str | None) -> WorkPlace | RecordingPlace | None:
    folders = _folders(tier_id) if tier_id else None
    return None if folders is None else _place(declaration, folders)


def _place(declaration: BookDeclaration, folders: TierFolders) -> WorkPlace | RecordingPlace:
    if isinstance(folders, RecordedFolders):
        return RecordingPlace(folders.tier_id, folders.ops)
    return WorkPlace(folders.agent_folder, declaration.place.expanduser() if declaration.boundary is not None else None)
