"""Setting the rows of a book against the rules as they are now: the open rows, the provisional rows and the live entries of the proposals that the rules
would refuse today, each with the codes it would be refused for and the one to tell (`rows_off_the_rules`), and the lines that are not told yet
(`untold_lines`). The question is the one every other place asks, `confirm_problems` (a row) and `entry_problems` (an entry of a proposal): a row made
before a rule, or put forward under a parent that has closed since, is found here, and so is a milestone whose work is all closed with no proof of having been reached (listed only:
`rows_to_tell` leaves it out of what is sent). Called by `doors/follow_notice.py` (when Deck is deployed) and
`routes/deck.py` (`mine` says how many rows of the tier are off the rules until they are mended). Reads only.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Mapping, Sequence

from backend._common import config as _config

from backend.deck.item import Item
from backend.deck.proposal import EntryKind, Proposal
from backend.deck.rules.confirm_rules import confirm_problems
from backend.deck.rules.dates import parse_time
from backend.deck.rules.due_reach import DUE_BEYOND_CODE, day_beyond_reach, followed_of, rows_needed
from backend.deck.rules.labels_wanted import labels_wanted
from backend.deck.rules.milestone_question import REACH_EVIDENCE_UNWRITTEN, is_reach_unwritten
from backend.deck.rules.operator_do import do_story_problems
from backend.deck.rules.prerequisites import depends_unwritten, rows_with_lines
from backend.deck.rules.proposal_rules import entry_is_live
from backend.deck.rules.question_place import NOT_ON_THIS_ROW, stands_with_nothing_asked
from backend.deck.rules.question_rules import form_problems, holds_asked_question
from backend.deck.rules.required_fields import entry_value_problems, is_blank
from backend.deck.rules.why_end_rules import standing_problems
from backend.deck.service import proposal_service
from backend.deck.store import event_log, item_rows, label_rows, link_rows, proposal_rows
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, EventKind, Level, LinkKind, State, WriterKind
from backend.deck.writer import CLIENT_WRITER_ID


# How a question that is not in the form the operator reads stands in the line that names it.
QUESTION_WHERE = "問い"
# An open standing row (one with a `permanent_key`): Deck no longer makes them, and one left open is closed by its holder once nothing open is left below it.
STANDING_OPEN = "standing_row_open"
# The codes `mine` lists and no notice carries: the holder reads them at its next look, and no tab is woken for them.
LISTED_ONLY_CODES = frozenset({REACH_EVIDENCE_UNWRITTEN})


@dataclass(frozen=True, slots=True)
class OffRule:
    """A row (or an entry of a proposal) the rules would refuse now: `item` the row, `codes` what it would be refused for, `to` the tab or tier to tell, `tier`
    the tier that holds it, `where` how it stands ("" for a row, `提案 <name> の項目 <number>` for an entry of a proposal, `QUESTION_WHERE` for the question a task asks)."""

    item: Item
    codes: tuple[str, ...]
    to: str
    tier: str
    where: str = ""
    #: Whether the due day is past the line also when the rows finished early are counted: only that is sent.
    late_by_itself: bool = False

    @property
    def line(self) -> str:
        """The line that says it: the row's number, where it stands when it is an entry, and the codes (no title: a title that changes is not a new fault).
        The same line is the mark that it was told."""
        return f"#{self.item.id}{f' ({self.where})' if self.where else ''}: {', '.join(self.codes)}"


def holder_of(item: Item) -> str:
    """The tier that holds an open row: the owner of a project or a milestone, the assignee of a task (the operator's own rows and goals are held by no tab)."""
    if item.level in (Level.PROJECT, Level.MILESTONE):
        return item.owner or ""
    if item.level is Level.TASK:
        return "" if item.assignee in (None, OPERATOR) else item.assignee or ""
    return ""


def _holder_to_tell(item: Item, items: Mapping[int | None, Item]) -> str:
    """`holder_of`, and for a row that names nobody (a task with no assignee, a project with no owner) the tier of its own owner, else of the nearest row above
    that a tier owns."""
    if named := holder_of(item):
        return named
    if not is_blank(item.assignee if item.level is Level.TASK else item.owner) or item.level is Level.GOAL:
        return ""
    row: Item | None = item
    seen: set[int | None] = set()
    while row is not None and row.id not in seen:
        seen.add(row.id)
        if not is_blank(row.owner) and row.owner != OPERATOR:
            return row.owner or ""
        row = items.get(row.parent_id)
    return ""


def _owner_above(item: Item, items: Mapping[int | None, Item]) -> str:
    """The tier of the nearest row above `item` that a tier owns, empty when none does."""
    row = items.get(item.parent_id)
    seen: set[int | None] = set()
    while row is not None and row.id not in seen:
        seen.add(row.id)
        if not is_blank(row.owner) and row.owner != OPERATOR:
            return row.owner or ""
        row = items.get(row.parent_id)
    return ""


def rows_off_the_rules(database: DeckDatabase) -> list[OffRule]:
    """Every open or provisional row, and every live entry of a change or a cancel, that the rules would refuse now. A row put back to provisional is left out
    (it is held as the row it was). A standing row left open is off the rules as a whole (`STANDING_OPEN`, told to its holder; one with no holder, a goal,
    is closed by the operator once the rows below are), whatever its fields."""
    found: list[OffRule] = []
    with database.reading() as connection:
        items = {item.id: item for item in item_rows.list_all(connection)}
        bundles: dict[int, Proposal] = {bundle.id: bundle for bundle in proposal_rows.list_proposals(connection)}
        entries = proposal_rows.all_entries(connection)
        backed = proposal_rows.live_back_marks(connection)
        links = link_rows.list_all(connection)
        now, depended = parse_time(database.now()), rows_needed(links, items)
        with_lines = rows_with_lines(links)
        every_item, label_names = list(items.values()), label_rows.names_by_item(connection)
        labelled = label_names.keys()
        needed: dict[int, list[Item | None]] = {}
        for link in links:
            if link.kind is LinkKind.DEPENDS:
                needed.setdefault(link.item_id, []).append(items.get(link.other_id) if link.other_id is not None else None)
        said_by = {entry.item_id: bundles[entry.proposal_id] for entry in entries if entry.kind is EntryKind.ADD and entry.settled_at is None and entry.proposal_id in bundles}
        for item in items.values():
            if item.state in CLOSED_STATES or item.id in backed:
                continue
            if item.permanent_key is not None:
                if holder := holder_of(item):
                    found.append(OffRule(item, (STANDING_OPEN,), holder, holder))
                continue
            if holds_asked_question(item) and (asked := _question_form_codes(item)):
                found.append(OffRule(item, tuple(asked), item.counterpart_tab or holder_of(item), holder_of(item), QUESTION_WHERE))
            # a task for the operator is held by no tier: what it lacks is its maker's to write
            if item.is_operators_task and (lacking := do_story_problems(item)) and _made_by_a_tab(connection, item):
                owner = _owner_above(item, items)
                if to := item.counterpart_tab or owner:
                    found.append(OffRule(item, tuple(lacking), to, owner))
            codes = list(dict.fromkeys([*confirm_problems(item, items.get(item.parent_id)), *standing_problems(item, company_book=database.is_company), *labels_wanted(item, every_item, labelled),
                                        *(entry_value_problems(item) if item.state is State.DOING else []),
                                        *(["missing_field:depends"] if depends_unwritten(item, item.id in with_lines) else []),
                                        *([REACH_EVIDENCE_UNWRITTEN] if is_reach_unwritten(item, every_item, links) else []),
                                        *([NOT_ON_THIS_ROW] if stands_with_nothing_asked(
                                            item, needed=needed.get(item.id or 0, []),
                                            asked_together=not set(label_names.get(item.id or 0, ())).isdisjoint(_config.DECK_SHARED_QUESTION_LABELS)) else [])]))
            followed, late_by_itself = followed_of(item, items), False
            if now and (latest := day_beyond_reach(item, depended.get(item.id or 0, []), now, followed=followed)):
                codes.append(f"{DUE_BEYOND_CODE}:{latest.isoformat()}")
                late_by_itself = day_beyond_reach(item, depended.get(item.id or 0, []), now, followed=followed, count_closed=True) is not None
            if not codes:
                continue
            bundle = said_by.get(item.id) if item.state is State.PROVISIONAL else None
            holder = _holder_to_tell(item, items)
            to = bundle.tab if bundle is not None else holder
            if to:
                found.append(OffRule(item, tuple(codes), to, bundle.tier if bundle is not None and bundle.tier else holder, late_by_itself=late_by_itself))
        for entry in entries:
            item, bundle = items.get(entry.item_id), bundles.get(entry.proposal_id)
            if entry.kind is EntryKind.ADD or item is None or bundle is None or not entry_is_live(entry, item):
                continue
            if codes := proposal_service.entry_problems(connection, entry, item):
                found.append(OffRule(item, tuple(codes), bundle.tab, bundle.tier or holder_of(item), f"提案 {bundle.name} の項目 {entry.id}"))
    return found


def rows_to_tell(off: Sequence[OffRule]) -> list[OffRule]:
    """The rows of `off` with the codes a notice carries (`LISTED_ONLY_CODES` left out); a row with none of those is not told. A due day past the line
    is told without its day, which moves with the time, so that it is told once; one that is past it only because the rows before it were finished
    early is not told."""
    return [replace(found, codes=codes) for found in off if (codes := _codes_to_tell(found))]


def _codes_to_tell(found: OffRule) -> tuple[str, ...]:
    codes: list[str] = []
    for code in found.codes:
        if code.partition(":")[0] == DUE_BEYOND_CODE:
            if found.late_by_itself:
                codes.append(DUE_BEYOND_CODE)
        elif code not in LISTED_ONLY_CODES:
            codes.append(code)
    return tuple(codes)


def _made_by_a_tab(connection, item: Item) -> bool:
    """Whether the record says a tab made the row: a task the operator made themselves is asked nothing."""
    return any(event.kind is EventKind.CREATED and event.writer_kind is WriterKind.TAB and event.writer_id != CLIENT_WRITER_ID
               for event in event_log.read(connection, item.id or 0))


def _question_form_codes(item: Item) -> list[str]:
    """What the question a task asks lacks of the form the operator reads it in (`rules/question_rules.py`): a question asked before the form was asked for."""
    return form_problems(question=item.wait_condition, recommendation=item.recommendation, conclusion=item.conclusion, since_last=item.since_last,
                         now_state=item.now_state, outcomes=item.outcomes, candidates=item.candidates)


def untold_lines(off: list[OffRule], told: list[tuple[str, str]]) -> dict[str, list[str]]:
    """{the one to tell: the lines of `off` that none of the `told` notices of that one carries}, in the order of the rows."""
    said = {(to, line) for to, detail in told for line in detail.splitlines()}
    lines: dict[str, list[str]] = {}
    for found in off:
        if (found.to, found.line) not in said:
            lines.setdefault(found.to, []).append(found.line)
    return lines
