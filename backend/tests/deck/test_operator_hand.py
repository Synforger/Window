"""The operator's own hand through the operator's doors: one table presses every write of the screen and says what each is refused with (nothing but the list of
`rules/operator_refusals.py` and the shape of a call), and the tabs, which are asked as before, write after it."""
from __future__ import annotations

from datetime import date
from typing import Any, Callable

import pytest

from backend.deck.doors.open_books import database_of
from backend.deck.store.book_declarations import read_declarations
from backend.tests.deck.builders import DO_STORY, ESTIMATES, asked_form, emptied
from backend.tests.deck.deck_env import DECK_TIER_ID, deck_env, make_tree, wait_for  # noqa: F401

BOOK = "personal"
# Days far ahead, inside the span of the tree `make_tree` builds.
START, DUE = "2099-12-01", "2099-12-20"


class World:
    """The tree of `make_tree` with the writes of the screen and of a tab on it."""

    def __init__(self, env) -> None:
        self.env = env
        self.ids = make_tree(env)
        self.goal, self.project, self.task = self.ids["goal"], self.ids["project"], self.ids["task"]

    # --- the operator's doors ---
    def make(self, **fields: Any):
        return self.env.screen.post("/deck/operator/items", json={"book": BOOK, "fields": fields})

    def edit(self, item: int, **changes: Any):
        return self.env.screen.patch(f"/deck/operator/items/{BOOK}/{item}", json={"changes": changes})

    def move(self, item: int, to: str, **more: Any):
        return self.env.screen.post(f"/deck/operator/items/{BOOK}/{item}/state", json={"to": to, **more})

    def run(self, *items: int):
        return self.env.screen.post("/deck/operator/run", json={"rows": [{"book": BOOK, "item": item} for item in items]})

    def link(self, item: int, kind: str, other: int):
        return self.env.screen.post("/deck/operator/links", json={"book": BOOK, "item_id": item, "kind": kind, "other_id": other})

    # --- a tab's doors ---
    def tab_make(self, **fields: Any):
        return self.env.client.post("/deck/items", json={"tab": "ses_deck", "book": BOOK, "fields": fields})

    def tab_move(self, item: int, to: str, **more: Any):
        return self.env.client.post(f"/deck/items/{BOOK}/{item}/state", json={"tab": "ses_deck", "to": to, **more})

    def tab_edit(self, item: int, **changes: Any):
        return self.env.client.patch(f"/deck/items/{BOOK}/{item}", json={"tab": "ses_deck", "changes": changes})

    # --- rows ---
    def another(self, **fields: Any) -> int:
        made = self.tab_make(**{"level": "task", "no_depends": True, "parent_id": self.project, "title": "Another", "assignee": "me",
                                "done_condition": "it works", "start_planned": START, "due": DUE, **ESTIMATES, **fields})
        assert made.status_code == 200, made.text
        return made.json()["item"]["id"]

    def moved(self, item: int, to: str, **more: Any) -> int:
        answer = self.move(item, to, **more)
        assert answer.status_code == 200, answer.text
        return item

    def old(self, *fields: str, item: int | None = None) -> int:
        """A row that was made before `fields` were asked for: they are empty."""
        number = item or self.task
        emptied(database_of(read_declarations().find(BOOK)), number, *fields)
        return number

    def read(self, item: int) -> dict:
        return self.env.client.get(f"/deck/items/{BOOK}/{item}", params={"tab": "ses_deck"}).json()["item"]

    def off_rule(self) -> dict[int, list[str]]:
        found = self.env.client.get("/deck/mine", params={"tab": "ses_deck"}).json()["off_rule"]
        return {one["id"]: one["codes"] for one in found}

    def waits_for_an_answer(self) -> int:
        asked = self.env.client.post(f"/deck/items/{BOOK}/{self.task}/ask", json={
            "tab": "ses_deck", "question": "Which size?", "recommendation": "small", "candidates": ["small", "large"], "due": DUE,
            **asked_form(["small", "large"])})
        assert asked.status_code == 200, asked.text
        return self.task


def codes_of(response) -> list[str]:
    body = response.json()
    if response.status_code == 422:
        return ["not_a_body_of_the_door"]
    if response.status_code == 200:
        return [one["code"] for one in body.get("refused", [])]
    return body["detail"]["params"]["codes"]


def _theme_loop(w: World):
    under = w.make(level="goal", title="Under", parent_id=w.goal).json()["item"]["id"]
    return w.link(w.goal, "theme", under)


def _dependency_loop(w: World):
    other = w.another()
    assert w.link(other, "depends", w.task).status_code == 200
    return w.link(w.task, "depends", other)


def _milestone(w: World, due: str = "2099-12-28") -> int:
    return w.make(level="milestone", title="Milestone", parent_id=w.goal, owner=DECK_TIER_ID, due=due, done_condition="held").json()["item"]["id"]


def _run_twice(w: World):
    assert codes_of(w.run(w.task)) == []
    return w.run(w.task)


def _run_doing(w: World):
    assert w.tab_move(w.task, "doing").status_code == 200
    return w.run(w.task)


def _new_order_of_some(w: World):
    w.another()
    return w.env.screen.post(f"/deck/operator/items/{BOOK}/reorder", json={"parent_id": w.project, "ids": [w.task]})


def _done_with_an_open_dependency(w: World):
    assert w.link(w.task, "depends", w.another()).status_code == 200
    return w.move(w.task, "done")


def _doing_with_an_open_dependency(w: World):
    assert w.link(w.task, "depends", w.another()).status_code == 200
    return w.move(w.task, "doing")


def _someday(w: World) -> int:
    return w.moved(w.task, "someday")


def _put_away_a_followed_day(w: World):
    assert w.edit(w.task, due_follows="operator").status_code == 200
    return w.move(w.task, "someday")


Press = Callable[[World], Any]

# What the operator is refused: the rows that would break the book, the dates taken off, what cannot be read, a row that is not there and a run of what is begun or closed.
REFUSED: dict[str, tuple[Press, list[str]]] = {
    "a dependency that closes a loop": (_dependency_loop, ["dependency_loop"]),
    "a theme under itself": (_theme_loop, ["theme_cycle"]),
    "a dependency across levels": (lambda w: w.link(w.task, "depends", w.project), ["depends_same_level"]),
    "a theme line from a task": (lambda w: w.link(w.task, "theme", w.goal), ["theme_link_not_for_task"]),
    "a milestone line from a task": (lambda w: w.link(w.task, "milestone", _milestone(w)), ["milestone_line_project_or_milestone_to_milestone"]),
    "a task under a task": (lambda w: w.make(level="task", title="Under", parent_id=w.task), ["parent_must_be:project_or_goal_or_milestone"]),
    "a project done over an open task": (lambda w: w.move(w.project, "done"), ["open_row_below"]),
    "a project cancelled over an open task": (lambda w: w.move(w.project, "cancelled"), ["open_row_below"]),
    "an empty title": (lambda w: w.edit(w.task, title=""), ["empty_title"]),
    "a due day taken off": (lambda w: w.edit(w.task, due=None), ["missing_field:due"]),
    "a start taken off": (lambda w: w.edit(w.task, start_planned=None), ["missing_field:start_planned"]),
    "the due day of a project taken off": (lambda w: w.edit(w.project, due=""), ["missing_field:due"]),
    "a day that is no day": (lambda w: w.edit(w.task, due="soon"), ["invalid_date:due"]),
    "a number below zero": (lambda w: w.edit(w.task, actual_hours=-1), ["negative_amount:actual_hours"]),
    "a row that is not there": (lambda w: w.move(9999, "done"), ["not_found"]),
    "a run of a row that is begun": (_run_doing, ["not_runnable:doing"]),
    "a run pressed twice": (_run_twice, ["already_running"]),
    "a run of a done row": (lambda w: w.run(w.moved(w.task, "done")), ["not_runnable:done"]),
    "a run of a cancelled row": (lambda w: w.run(w.moved(w.task, "cancelled")), ["not_runnable:cancelled"]),
    "a move back to provisional": (lambda w: w.move(w.task, "provisional"), ["not_a_body_of_the_door"]),
    # the shape of a call, which the doors do not take from anyone
    "the parent changed by an edit": (lambda w: w.edit(w.task, parent_id=w.goal), ["field_not_editable:parent_id"]),
    "the level changed by an edit": (lambda w: w.edit(w.task, level="project"), ["field_not_editable:level"]),
    "an answer to a row that asks nothing": (lambda w: w.env.screen.post("/deck/operator/answer", json={"book": BOOK, "item_id": w.task, "text": "yes"}), ["not_the_operators"]),
    "an order that names some of the rows": (_new_order_of_some, ["not_exactly_the_children"]),
}

PASSES: dict[str, Press] = {
    "a task with a title only": lambda w: w.make(level="task", title="Bare"),
    "a task with a title and a parent": lambda w: w.make(level="task", title="Bare", parent_id=w.project),
    "a task of theirs with no due day": lambda w: w.make(level="task", title="Mine", parent_id=w.project, assignee="operator"),
    "a project with a title and a parent": lambda w: w.make(level="project", title="Bare", parent_id=w.goal),
    "a theme with a title only": lambda w: w.make(level="goal", title="Bare"),
    "a milestone with a title only": lambda w: w.make(level="milestone", title="Bare"),
    "an assignee emptied": lambda w: w.edit(w.task, assignee=""),
    "a condition emptied": lambda w: w.edit(w.task, done_condition=""),
    "a purpose and an owner emptied": lambda w: w.edit(w.project, purpose="", owner=""),
    "a due day after the deadline above": lambda w: w.edit(w.task, due="2100-01-05"),
    "a due day before the start above": lambda w: w.edit(w.task, due="1999-01-01"),
    "a start before the start above": lambda w: w.edit(w.task, start_planned="1999-01-01"),
    "a deadline with nobody named": lambda w: w.edit(w.task, deadline="2099-12-24"),
    "a due day after the milestone's": lambda w: w.make(level="task", title="Late", parent_id=_milestone(w, "2099-12-10"), due=DUE),
    "the title of a row with no condition": lambda w: w.edit(w.old("done_condition"), title="Renamed"),
    "a wait of a row with no condition": lambda w: w.move(w.old("done_condition"), "waiting"),
    "done with no proof and no actuals": lambda w: w.move(w.task, "done"),
    "done with an open dependency": _done_with_an_open_dependency,
    "done twice": lambda w: w.move(w.moved(w.task, "done"), "done"),
    "a question closed by done": lambda w: w.move(w.waits_for_an_answer(), "done"),
    "doing with no estimates": lambda w: w.move(w.old(*ESTIMATES), "doing"),
    "doing with an open dependency": _doing_with_an_open_dependency,
    "cancelled with no reason": lambda w: w.move(w.task, "cancelled"),
    "put away with a day that follows something": _put_away_a_followed_day,
    "put away while doing": lambda w: w.move(w.moved(w.task, "doing"), "someday"),
    "brought back to todo": lambda w: w.move(_someday(w), "todo"),
    "brought back to a wait": lambda w: w.move(_someday(w), "waiting"),
    "done from someday": lambda w: w.move(_someday(w), "done"),
    "a day written on a row put away": lambda w: w.edit(_someday(w), due=DUE),
    "done back to todo": lambda w: w.move(w.moved(w.task, "done"), "todo"),
    "done to cancelled": lambda w: w.move(w.moved(w.task, "done"), "cancelled"),
    "cancelled to doing": lambda w: w.move(w.moved(w.task, "cancelled"), "doing"),
    "a run of a row put away": lambda w: w.run(_someday(w)),
    "a run of a provisional row": lambda w: w.run(w.another(state="provisional")),
    "a run of a row that waits for an answer": lambda w: w.run(w.waits_for_an_answer()),
}


@pytest.mark.parametrize("name", list(REFUSED))
def test_the_operator_is_refused_what_would_break_the_book(deck_env, name: str) -> None:
    press, expected = REFUSED[name]
    found = codes_of(press(World(deck_env)))
    assert [code if expected != ["open_row_below"] else code.partition(":")[0] for code in found] == expected


@pytest.mark.parametrize("name", list(PASSES))
def test_the_operator_is_refused_nothing_else(deck_env, name: str) -> None:
    answer = PASSES[name](World(deck_env))
    assert (answer.status_code, codes_of(answer)) == (200, []), answer.text


def test_done_leaves_what_cannot_be_counted_empty_and_takes_the_wait_off(deck_env) -> None:
    w = World(deck_env)
    w.old("actual_head_pct", "actual_children_pct", "actual_hours", item=w.waits_for_an_answer())
    row = w.move(w.task, "done").json()["item"]
    assert [row[name] for name in ("actual_head_pct", "actual_children_pct", "actual_hours")] == [None, None, None]
    assert (row["state"], row["waiting_on"], row["wait_condition"], row["answer"]) == ("done", None, None, None)


def test_a_row_brought_back_gets_today_where_days_are_asked(deck_env) -> None:
    w = World(deck_env)
    w.old("start_planned", item=_someday(w))
    row = w.move(w.task, "todo").json()["item"]
    assert (row["due"], row["start_planned"], row["due_follows"]) == (date.today().isoformat(), date.today().isoformat(), None)


def test_a_run_brings_in_a_row_put_away_and_a_provisional_one(deck_env) -> None:
    w = World(deck_env)
    idea = w.another(state="provisional", title="Idea")
    _someday(w)
    assert codes_of(w.run(w.task, idea)) == []
    assert [(row["state"], bool(row["run_at"])) for row in (w.read(w.task), w.read(idea))] == [("todo", True), ("todo", True)]


def test_putting_a_running_row_away_takes_it_out_of_the_run_and_only_the_operators_move_says_stop(deck_env) -> None:
    w = World(deck_env)
    second = w.another()
    for item in (w.task, second):
        assert w.tab_move(item, "doing").status_code == 200
        assert deck_env.client.post(f"/deck/items/{BOOK}/run", json={"tab": "ses_deck", "items": [item], "operator_said": True}).status_code == 200
    stops = lambda: [text for _, text in deck_env.typed if 'kind="run_stop"' in text]  # noqa: E731
    assert w.tab_move(second, "todo").status_code == 200
    assert w.tab_move(second, "someday").status_code == 400 and w.tab_move(second, "someday", operator_said=True).status_code == 200
    assert w.read(second)["run_at"] is None and stops() == []
    w.moved(w.task, "someday")
    assert w.read(w.task)["run_at"] is None and wait_for(lambda: len(stops()) == 1)
    assert f"#{w.task}" in stops()[0]


@pytest.mark.parametrize("state", ["todo", "provisional"])
def test_a_tab_makes_no_task_without_its_estimates_and_a_task_of_the_operators_needs_none(deck_env, state: str) -> None:
    w = World(deck_env)
    fields = {"level": "task", "no_depends": True, "parent_id": w.project, "title": "T", "done_condition": "x", "start_planned": START, "due": DUE, "state": state}
    assert codes_of(w.tab_make(**fields, assignee="me")) == [f"missing_field:{name}" for name in ESTIMATES]
    assert w.tab_make(**{**fields, "state": "todo"}, assignee="operator", **DO_STORY).status_code == 200


def test_a_tab_is_asked_as_before(deck_env) -> None:
    w = World(deck_env)
    other = w.another()
    assert codes_of(w.tab_move(w.task, "done")) == ["evidence_required"]
    assert codes_of(w.tab_move(w.task, "cancelled")) == ["cancel_reason_required"]
    assert codes_of(w.tab_edit(w.task, due=None)) == ["missing_field:due"]
    assert codes_of(w.tab_edit(w.task, title="")) == ["empty_title"]
    assert w.tab_move(w.task, "doing").status_code == 200
    assert codes_of(w.tab_move(w.task, "someday")) == ["move_not_allowed:doing>someday"]
    assert codes_of(w.tab_move(w.old(*ESTIMATES, item=other), "doing")) == [f"missing_field:{name}" for name in ESTIMATES]


def test_a_tab_writes_after_the_operator_without_taking_their_values_off(deck_env) -> None:
    w = World(deck_env)
    done, dropped, kept = w.task, w.another(title="Dropped"), w.another(title="Kept")
    w.moved(done, "done")
    w.moved(dropped, "cancelled")
    w.moved(kept, "someday")
    assert w.edit(kept, due=DUE).status_code == 200
    for item in (done, dropped, kept):
        answer = w.tab_edit(item, description="What was found")
        assert answer.status_code == 200, answer.text
    assert w.read(kept)["due"] == DUE and kept not in w.off_rule()


def test_what_the_operator_leaves_unfilled_is_listed_to_the_tier_that_holds_the_row(deck_env) -> None:
    w = World(deck_env)
    begun = w.old(*ESTIMATES, item=w.another(title="Begun"))
    w.moved(begun, "doing")
    assert w.edit(w.task, assignee="").status_code == 200
    off = w.off_rule()
    assert [f"missing_field:{name}" for name in ESTIMATES] == [code for code in off[begun] if code.startswith("missing_field:estimate")]
    assert "missing_field:assignee" in off[w.task]
