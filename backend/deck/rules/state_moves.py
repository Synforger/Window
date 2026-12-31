"""Which state a row may move to, and who may move it. Pure: it takes the row before and after the
move, the parent and the writer, and answers with the codes of what is wrong, an empty list when the move may go.

The operator's own hand moves a row from any state to any other but `provisional`, and is stopped only by what `rules/operator_refusals.py` lists; the rules
below are those of a tab.

The moves: a provisional row leaves toward `todo`, `doing`, `waiting` and `someday` only by the operator's hand or on the operator's own words; a tab may still cancel it, and
its holder may close it as done with the proof, kept provisional (the work was done while the row waited for the operator: `kept_provisional`), a task is done
only with its proof, a task of the operator's is closed by its maker on the operator's words or on a command the operator ran after the row was made, a row that needs a human answer is done only by a human write or one that quotes the operator, a project is closed by its owner, a
task by its assignee, a task whose `done_check` holds by Deck's own look at the machine (`Writer.is_check`: no actuals are asked, and a row of a tier that needs a human answer stays), a theme's state is moved and a milestone is closed by the operator's screen only (`operator_only:goal`,
`operator_only:milestone`; one still provisional is only a proposal, so a tab may cancel it), a row that still names whom it waits on is not done, a row whose dependency is
not closed is neither taken up nor done, a row is cancelled only with a reason, a task enters `doing` only with
its estimates and `done` only with its actuals, and a standing row is closed only when no open row is left below it.
A tab does not stop a task of the run without the operator's words (`run_wait_problems`, asked of a change of fields too): it does not put it to wait, name whom it
waits on, or put it away (`run_row_cannot_wait`), but for a wait with a time it starts at by itself (`wait --until`); a question to the operator (`ask`) is no move of this table.
Going back to provisional has its own rule, `back_problems`: a row that is not closed goes back on the operator's words, by any tab that carries them, and
nothing but its state changes (`back_holder` says whose bundle it goes into). Used by `service/item_service.py`.
"""
from __future__ import annotations

from typing import Sequence

from backend.deck.item import Item
from backend.deck.rules.dates import parse_time
from backend.deck.rules.operator_refusals import stops
from backend.deck.rules.prerequisites import is_met
from backend.deck.rules.required_fields import entry_value_problems, is_blank, item_problems
from backend.deck.vocabulary import CLOSED_STATES, OPERATOR, Level, State
from backend.deck.writer import CLIENT_WRITER_ID, Writer

ALLOWED_MOVES: dict[State, frozenset[State]] = {
    State.PROVISIONAL: frozenset({State.TODO, State.DOING, State.WAITING, State.SOMEDAY, State.DONE, State.CANCELLED}),
    State.TODO: frozenset({State.DOING, State.WAITING, State.SOMEDAY, State.DONE, State.CANCELLED}),
    State.DOING: frozenset({State.TODO, State.WAITING, State.DONE, State.CANCELLED}),
    State.WAITING: frozenset({State.TODO, State.DOING, State.SOMEDAY, State.DONE, State.CANCELLED}),
    State.SOMEDAY: frozenset({State.TODO, State.DOING, State.CANCELLED}),
    State.DONE: frozenset({State.DOING}),
    State.CANCELLED: frozenset({State.TODO}),
}


# The closes a provisional row may take with no word of the operator's: the same permission and the same proof as the close of an open row (a done is
# judged by `_may_close` and by the done line of `item_problems`; a cancel by its reason), and the row stays provisional in the record (`kept_provisional`).
KEPT_PROVISIONAL_CLOSES = frozenset({State.DONE, State.CANCELLED})

# The states a row may be put back to provisional from (a row that is done or cancelled is closed, and one that is provisional is there already).
BACKABLE_STATES = frozenset({State.TODO, State.DOING, State.WAITING, State.SOMEDAY})


def move_problems(before: Item, after: Item, parent: Item | None, writer: Writer, prerequisites: Sequence[Item] = (),
                  open_below: Sequence[Item] = (), back_to: State | None = None) -> list[str]:
    """The codes of everything wrong with moving `before` to `after` (the same row with the new state and what the move
    carries: the proof of a done, the reason of a cancel) by `writer`. `prerequisites` are the rows of this book that
    `before` depends on; `open_below` are the rows under `before`, at any depth, that are not closed (read only for a standing
    row that is being closed). `back_to` is the state `before` was put back to provisional from, when it carries that mark."""
    if back_to is not None and before.state is State.PROVISIONAL:
        # A row put back to provisional carries only the mark that its shape waits for the operator: it moves as the row it was (`back_to`), and the
        # move to that state itself only takes the mark's state off.
        if after.state is back_to:
            return []
        before = before.with_changes(state=back_to)
    if after.state is before.state:
        return ["already_in_state"]
    if after.state not in ALLOWED_MOVES[before.state] and (found := stops(writer, [f"move_not_allowed:{before.state.value}>{after.state.value}"])):
        return found
    if before.permanent_key is not None and after.state in CLOSED_STATES and open_below and (found := stops(writer, ["permanent_cannot_close"])):
        return found
    problems = run_wait_problems(before, after, writer) or _permission_problems(before, after, writer)
    if problems:
        return problems
    # a row Deck closes by its own look is not work a tab did, so no actuals are asked
    entry = [] if writer.is_check else entry_value_problems(after)
    return stops(writer, [*_waiting_problems(after), *_dependency_problems(after, prerequisites), *item_problems(after, parent), *entry])


def run_wait_problems(before: Item, after: Item, writer: Writer) -> list[str]:
    """`run_row_cannot_wait` for a tab's write that stops a task of the run with no word of the operator's (`_stops_in_run`)."""
    if writer.answers_for_human or writer.is_check or writer.id == CLIENT_WRITER_ID or not _stops_in_run(before, after):
        return []
    return ["run_row_cannot_wait"]


def leaves_the_run(before: Item, after: Item, writer: Writer) -> bool:
    """Whether the write takes the row out of the run because a tab holds it on the operator's words: it stops it (`_stops_in_run`), or writes anew what a
    row of the run that waits already waits for."""
    if writer.is_human or not writer.operator_said or before.run_at is None:
        return False
    rewritten = after.state is State.WAITING and after.wait_until is None and (before.waiting_on, before.wait_condition) != (after.waiting_on, after.wait_condition)
    return rewritten or _stops_in_run(before, after)


def _stops_in_run(before: Item, after: Item) -> bool:
    """Whether `before` is a task of the run and the write puts it into a wait or away, or names whom it waits on while it was in no wait. A row that waits
    already is mended as before. A wait with a time (`wait --until`) does not stop the row: it stays in the run, and Deck starts it then."""
    if after.wait_until is not None and after.state is not State.SOMEDAY:
        return False
    if before.run_at is None or before.level is not Level.TASK or before.state in CLOSED_STATES:
        return False
    if after.state is not before.state and after.state in (State.WAITING, State.SOMEDAY):
        return True
    return before.state is not State.WAITING and is_blank(before.waiting_on) and not is_blank(after.waiting_on)


def _permission_problems(before: Item, after: Item, writer: Writer) -> list[str]:
    if (found := _operator_only_problems(before, after, writer)):
        return found
    if writer.operator_ran_at is not None and not before.is_operators_task:
        return ["operator_ran_only_on_a_do"]
    if before.state is State.PROVISIONAL and after.state not in KEPT_PROVISIONAL_CLOSES and not writer.answers_for_human:
        return ["operator_only:confirm_provisional"]
    if after.state is State.DONE and before.needs_human and not writer.answers_human_row and not (writer.is_check and before.is_operators_task):
        return ["human_answer_required"]
    if after.state is State.DONE and not writer.is_human and not writer.is_check:
        if not _may_close(before, writer):
            return [f"not_the_closer:{before.level.value}"]
        if before.is_operators_task and not writer.answers_for_human:
            return _hand_problems(before, writer)
    return []


def _hand_problems(item: Item, writer: Writer) -> list[str]:
    """What a tab that carries no word of the operator's lacks to close the do `item`: a command the operator ran after the row was made (`no_operator_command`
    for one that is not later than that, or a time that cannot be read), else the operator's word (`operator_words_required:do`). A row keeps when it was made to
    the second, so the two are compared to the second: a command of the same second may have been run before the row was made, and is not counted."""
    if writer.operator_ran_at is None:
        return ["operator_words_required:do"]
    ran, made = parse_time(writer.operator_ran_at), parse_time(item.created_at)
    return [] if ran is not None and made is not None and ran.replace(microsecond=0) > made else ["no_operator_command"]


def _operator_only_problems(before: Item, after: Item, writer: Writer) -> list[str]:
    """A theme keeps no state of its own that a tab moves, and a milestone is closed (done or cancelled) by the operator's screen only: the day-by-day work of a tab
    is never what says a theme is put away or a milestone is reached. A theme or a milestone that is still provisional is a proposal a tab may cancel."""
    if writer.is_human:
        return []
    if before.level is Level.GOAL and before.state is not State.PROVISIONAL:
        return ["operator_only:goal"]
    if before.level is Level.MILESTONE and after.state in CLOSED_STATES and not (before.state is State.PROVISIONAL and after.state is State.CANCELLED):
        return ["operator_only:milestone"]
    return []


def _waiting_problems(after: Item) -> list[str]:
    """A row that still names whom it waits on is not done: the answer comes back, `waiting_on` is emptied, then it is done."""
    return ["waiting_on_left"] if after.state is State.DONE and not is_blank(after.waiting_on) else []


def _dependency_problems(after: Item, prerequisites: Sequence[Item]) -> list[str]:
    """A row is taken up or done only when everything it depends on is done or cancelled: one code for each that is still open."""
    if after.state not in (State.DOING, State.DONE):
        return []
    return [f"dependency_open:{item.id}" for item in prerequisites if not is_met(item)]


def _may_close(item: Item, writer: Writer) -> bool:
    """Whether a tab may mark `item` done: the owner for a project, the assignee for a task, and for a task of the operator's the tab that made it
    (`counterpart_tab`). A theme and a milestone are the operator's."""
    if item.level is Level.PROJECT:
        return writer.tier is not None and writer.tier == item.owner
    if item.level is not Level.TASK:
        return False
    if writer.tier is not None and writer.tier == item.assignee:
        return True
    return item.is_operators_task and item.counterpart_tab is not None and writer.id == item.counterpart_tab


def back_problems(item: Item, writer: Writer) -> list[str]:
    """The codes of what is wrong with putting `item` back to provisional by `writer`: a row that is closed, a standing row (which says nothing the
    operator has to decide), and a write that carries no word of the operator's. The operator's words are the whole permission: a tab that carries
    them may put back a row of any tier whose book it reads (the book door judges that), since the words were said in its conversation and are not
    the holder's to give. Only the state moves, so no field is judged."""
    if item.state in CLOSED_STATES:
        return ["back_row_closed"]
    if item.permanent_key is not None:
        return ["permanent_cannot_go_back"]
    if not writer.answers_for_human:
        return ["needs_approval:back_to_provisional"]
    return []


def back_holder(item: Item, writer: Writer) -> str:
    """The tier whose bundle a row put back goes into: the writer's own tier when it holds the row (or the row is held by no tier: a goal, the
    operator's row), else the tier that does (a project's owner, a task's assignee, else its owner)."""
    held = [value for value in ((item.owner, item.assignee) if item.level in (Level.PROJECT, Level.MILESTONE) else (item.assignee, item.owner)) if value and value != OPERATOR]
    if item.level is Level.GOAL or not held or (writer.tier is not None and writer.tier in held):
        return writer.tier or ""
    return held[0]
