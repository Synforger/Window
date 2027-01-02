"""One row of Deck as a value: the same set of fields for a goal, a milestone, a project and a task. Which of them a level
must fill is decided by `rules/required_fields.py`. Dates are `YYYY-MM-DD` text, times are ISO 8601 text with an offset.
Used by the rules and by the readers and writers of `store/`.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, replace
from typing import Any

from backend.deck.vocabulary import OPERATOR, Health, Level, State


@dataclass(frozen=True, slots=True)
class Item:
    """The fields are in the order the table keeps them. `owner` and `assignee` hold a tier's stable id (or the operator,
    or a person's name for `assignee`). `wait_condition` is the one line that says what must happen for a waiting row to
    go on. `source_name` and `source_id` are the key of a row that mirrors a row of an outside list: one pair names one
    row in a file. `request_text` is the first words of what was asked, as they were said: written when the row is made, never
    changed after. `next_step` is the one sentence that says what is done next on a task: the owner of the row rewrites it
    as the work moves. `work_path` is the folder of the row's writing (its `log.md`), a path from the folder of the agent that holds
    the row: `tabs deck work` writes it, and no other write does. `question_due` is the day the question a task waits on (`waiting_on`
    the operator) is to be answered by: `tabs deck ask` writes it and the answer empties it, and no other write does. `done_check` is the one line
    (`<kind> <arguments>`, `rules/done_check_rules.py`) that says how the machine sees a task of the operator's is done: the backend of
    the machine that holds the book looks at it and closes the row when it holds. `since_last`, `now_state` and `outcomes` are the three sentences a question is asked
    with besides its recommendation and conclusion: what happened since the operator last touched it and why it is asked again, how things stand now, and for each
    candidate (in the order of `candidates`) what the operator would see happen if they chose it. `tabs deck ask` writes them and no other write does. `origin` is where the row came
    from, the proof of why it was made: a link to the conversation the operator said it in (Deck writes it for a row made from the operator's words) or the address of the meeting or thread
    (the tab writes it); `for_whom` is who receives what a project makes. `next_check` is the day a waiting row is looked at next (asked when a row enters `waiting`, and when it is past the owner is told);
    `due_follows` is what the due day was fitted to (`deadline:<row>`, `event:<id>`, `after:<row>` or `operator`, `rules/due_follows.py`): a row with none holds a due day that is only an estimate. A task that holds neither shows the ones of the row above (`rules/why_of.py`).
    `overview` is the overview of a theme (level `goal`): what there is under it and what it was put up to aim at; the screens call it 概要.
    `no_depends` is the writer's word that nothing is needed first (drawing a `depends` line takes it back); `run_at` is when the row was put into the run,
    written by the run of the operator's screen and by a tab's `run` or `start` (`service/run_service.py`). `hold_reason` is why a row the operator asked for
    is held back: a tab says it with the write that holds the row (`rules/hold_reason.py`). `look_at` is what the operator opens to see what the row is about,
    each `<title>: <path or URL>` (`rules/look_at.py`).
    `estimate_source` says where `estimate_hours` came from (`records`, `tab`, `operator`; none for a row written before that was kept), `estimate_why` why a tab's hours
    stand as given, `estimate_read` what the tab read (JSON, `{"hours": 1.0}`) and `estimate_basis` how the read was corrected (JSON: factor, count, group, first)
    (`rules/estimate_hours.py`)."""

    id: int | None = None
    level: Level = Level.TASK
    parent_id: int | None = None
    title: str = ""
    description: str | None = None
    purpose: str | None = None
    owner: str | None = None
    assignee: str | None = None
    counterpart_tab: str | None = None
    waiting_on: str | None = None
    wait_condition: str | None = None
    deliverable: str | None = None
    done_condition: str | None = None
    done_evidence: str | None = None
    state: State = State.TODO
    cancel_reason: str | None = None
    start_planned: str | None = None
    start_actual: str | None = None
    due: str | None = None
    deadline: str | None = None
    deadline_with: str | None = None
    health: Health | None = None
    position: int = 0
    estimate_head_pct: float | None = None
    estimate_children_pct: float | None = None
    estimate_hours: float | None = None
    actual_head_pct: float | None = None
    actual_children_pct: float | None = None
    actual_hours: float | None = None
    needs_human: bool = False
    conclusion: str | None = None
    recommendation: str | None = None
    candidates: tuple[str, ...] = ()
    answer: str | None = None
    permanent_key: str | None = None
    source_name: str | None = None
    source_id: str | None = None
    created_at: str = ""
    updated_at: str = ""
    request_text: str | None = None
    next_step: str | None = None
    work_path: str | None = None
    question_due: str | None = None
    done_check: str | None = None
    since_last: str | None = None
    now_state: str | None = None
    outcomes: tuple[str, ...] = ()
    origin: str | None = None
    for_whom: str | None = None
    next_check: str | None = None
    wait_until: str | None = None
    due_follows: str | None = None
    overview: str | None = None
    no_depends: bool = False
    run_at: str | None = None
    hold_reason: str | None = None
    look_at: tuple[str, ...] = ()
    estimate_source: str | None = None
    estimate_why: str | None = None
    estimate_read: str | None = None
    estimate_basis: str | None = None

    @property
    def is_operators_task(self) -> bool:
        """Whether this is a task the operator does or confirms themselves. The one place that says it."""
        return self.level is Level.TASK and self.assignee == OPERATOR

    def with_changes(self, **changes: Any) -> Item:
        """A copy with the named fields replaced."""
        return replace(self, **changes)


FIELD_NAMES: tuple[str, ...] = tuple(field.name for field in fields(Item))
# What `update_item` may change. The rest moves through its own mouth: the level and the parent are fixed when the row is
# made, the state and the reason of a cancel move with `move_state`, the position with `reorder_children`, and the first words of
# what was asked (`request_text`) are written once and kept; the place of the row's writing (`work_path`) moves with `set_work_path`; `run_at` is written when a row is put into the run, and `wait_until` (the time a waiting row starts by itself) by `wait --until`.
EDITABLE_FIELDS: frozenset[str] = frozenset(FIELD_NAMES) - {
    "id", "level", "parent_id", "state", "cancel_reason", "position", "permanent_key", "source_name", "source_id",
    "created_at", "updated_at", "request_text", "work_path", "question_due", "since_last", "now_state", "outcomes",
    "run_at", "wait_until", "estimate_source", "estimate_read", "estimate_basis",
}
ESTIMATE_FIELDS = ("estimate_head_pct", "estimate_children_pct", "estimate_hours")
ACTUAL_FIELDS = ("actual_head_pct", "actual_children_pct", "actual_hours")
DATE_FIELDS = ("start_planned", "start_actual", "due", "deadline", "question_due", "next_check")
