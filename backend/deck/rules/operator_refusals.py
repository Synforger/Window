"""What stops a write of the operator's own hand, and what that hand leaves behind that does not stop a tab later. Every judgment of `rules/` is made for every
writer; for a human writer (`Writer.is_human`: the screen of this machine or of the other one) its codes pass through the one list here (`stops`), so a code that is
not on the list, one added later too, does not stop the operator. The list holds what would break the book: a line or a parent that cannot be, a loop, a row left
open under a closed one, an empty title, a value that cannot be read, a field its level does not carry, a row made closed. The dates of a row are not taken away by
an edit of the operator's (`removed_dates`). What is left unfilled is listed to the holder of the row (`service/follow_service.py`), which mends it; a value the
operator put in, or a field the operator left empty on a closed row, does not stop a tab's later write of something else (`without_left_by_operator`). A refusal
of the shape of a call (a field that cannot be edited, an answer to a row that asks nothing) is raised by the service itself and does not pass here. Pure. Used by
`rules/state_moves.py`, `rules/edit_rules.py`, `rules/confirm_rules.py` and `service/`.
"""
from __future__ import annotations

from typing import Sequence

from backend.deck.item import Item
from backend.deck.rules.required_fields import is_blank
from backend.deck.vocabulary import State
from backend.deck.writer import Writer

# The codes that stop the operator, by their whole text.
KEPT_CODES = frozenset({
    "empty_title",
    # where a row or a line cannot be
    "parent_not_allowed", "not_found", "not_found:parent", "parent_loop", "theme_cycle", "milestone_cycle", "dependency_loop", "link_to_itself",
    "need_other_or_external", "external_only_depends_of_task_or_project", "milestone_line_project_or_milestone_to_milestone", "milestone_already_parent",
    "theme_link_not_for_task", "theme_link_to_theme_only", "theme_already_parent", "depends_only_task_or_project", "depends_same_level",
    # a row left open under a closed one (an old standing row is closed only when nothing open is below it)
    "permanent_cannot_close",
    # a field its level does not carry, or a number that is written by itself
    "health_only_goal_or_project", "goal_has_no_estimate", "milestone_has_no_estimate", "no_depends_only_task_or_project", "counterpart_only_task",
    "estimate_from_children", "operator_task_takes_no_question", "source_needs_name_and_id",
    # a row is not made closed, or as a standing one
    "create_state_not_allowed", "permanent_key_not_allowed",
})
# The codes that stop the operator whatever follows the colon (a row's number, a field's name, the reason a value cannot be read).
KEPT_PREFIXES = ("parent_must_be:", "parent_closed:", "open_row_below:", "invalid_date:", "negative_amount:", "invalid_value:", "invalid_due_follows:")
# The reasons a `done_check` cannot be read. (`operator_task_only` is not one: it is what an operator's row given to a tab keeps, which the tab takes off.)
UNREADABLE_CHECKS = frozenset({"invalid_check:unreadable", "invalid_check:unknown_kind", "invalid_check:argument_count", "invalid_check:argument_form"})
# The dates an edit of the operator's does not take away (a row put away for `someday` holds none).
KEPT_DATES = ("due", "start_planned")


def stops(writer: Writer, codes: Sequence[str]) -> list[str]:
    """The codes of `codes` that stop `writer`: all of them for a tab, only those of the list for the operator. Going back to `provisional` is no move."""
    if not writer.is_human:
        return list(codes)
    return [code for code in codes if code in KEPT_CODES or code in UNREADABLE_CHECKS or code.startswith(KEPT_PREFIXES)
            or (code.startswith("move_not_allowed:") and code.endswith(f">{State.PROVISIONAL.value}"))]


def removed_dates(writer: Writer, before: Item, after: Item) -> list[str]:
    """`missing_field:<date>` for each due day or start an edit of the operator's takes off a row. A date that was empty before is not asked for."""
    if not writer.is_human or after.state is State.SOMEDAY:
        return []
    return [f"missing_field:{name}" for name in KEPT_DATES if not is_blank(getattr(before, name)) and is_blank(getattr(after, name))]


def without_left_by_operator(before: Item | None, after: Item, codes: Sequence[str]) -> list[str]:
    """`codes` less those that say something the row already held before this write and that only the operator's hand can have left there, so that a tab writing
    something else is not stopped (and does not take the operator's value off to get through): a day on a row put away for `someday`, a done row with no proof,
    a cancelled row with no reason, a start or a due day outside the span above that this write does not move. A write that puts one in is judged as before."""
    if before is None:
        return list(codes)
    left: set[str] = set()
    if before.state is after.state is State.SOMEDAY and (before.due, before.deadline) == (after.due, after.deadline):
        left.add("someday_has_no_dates")
    if before.state is after.state is State.DONE and is_blank(before.done_evidence) and is_blank(after.done_evidence):
        left.add("evidence_required")
    if before.state is after.state is State.CANCELLED and is_blank(before.cancel_reason) and is_blank(after.cancel_reason):
        left.add("cancel_reason_required")
    if before.start_planned == after.start_planned:
        left |= {"start_before_parent_start", "start_after_parent_deadline"}
    if before.due == after.due:
        left |= {"due_before_parent_start", "due_after_parent_deadline"}
        if is_blank(before.due) and before.due_follows == after.due_follows:
            left.add("due_follows_needs_due")
    return [code for code in codes if code not in left]
