"""The amounts of rows said by account, judged alone: an estimate turned into the account that pays it now by what 1% of each
window costs, what is left after what was used on either account, a row above saying the sum of the rows under it, and the
outlook counting what was used in the window of its day and what is left in the window of the due day."""
from __future__ import annotations

from datetime import date

from backend.deck.item import Item
from backend.deck.rules.account_use import MachineTable, Reckoning, Stamp, uses_of_rows
from backend.deck.rules.outlook_window import Window, figures_by_account, holder_of
from backend.deck.rules.spent_part import CHILDREN, HEAD, SpentPart, replaced
from backend.deck.rules.totals import Amounts
from backend.deck.vocabulary import State
from backend.tests.deck.builders import goal, project, task

WEIGHTS = {"personal": 2.0, "work": 1.0}
WRITTEN_ON_PERSONAL = {HEAD: Stamp("personal", 2.0), CHILDREN: Stamp("personal", 2.0)}
WEEK = {"personal": Window(date(2026, 12, 7), date(2026, 12, 14)), "work": Window(date(2026, 12, 7), date(2026, 12, 14))}


def table(account: str, weights: dict[str, float] = WEIGHTS) -> MachineTable:
    return MachineTable(lambda _tier: (account, account), weights.get)


def reckoned(account: str, parts=None, stamps=None, weights: dict[str, float] = WEIGHTS) -> Reckoning:
    now = table(account, weights)
    return Reckoning(lambda _item_id: now, parts or {}, stamps or {})


def tree(*leaves: Item) -> list[Item]:
    return [goal().with_changes(id=1), project().with_changes(id=2),
            *(leaf.with_changes(id=3 + number, parent_id=2) for number, leaf in enumerate(leaves))]


def use_json(items: list[Item], reckoning: Reckoning, row: int) -> dict | None:
    by_id = {item.id: item for item in items}
    found = uses_of_rows(items, lambda item: holder_of(item, by_id), reckoning).get(row)
    return None if found is None else found.as_json()


def used(account: str, pct: float, side: str = HEAD, day: str = "2026-12-08") -> SpentPart:
    return SpentPart(side, account, "home", day, pct=pct, cost_per_pct=WEIGHTS[account])


def test_what_was_used_stays_on_its_account_and_only_what_is_left_moves_to_the_new_one_in_its_percent() -> None:
    items = tree(task(estimate_head_pct=5.0, estimate_children_pct=1.0))
    parts = {3: [used("personal", 1.0)]}
    before = use_json(items, reckoned("personal", parts, {3: WRITTEN_ON_PERSONAL}), 3)
    assert before["estimate"] == [{"side": "head", "account": "personal", "pct": 5.0}, {"side": "children", "account": "personal", "pct": 1.0}]
    assert before["left"] == [{"side": "head", "account": "personal", "pct": 4.0}, {"side": "children", "account": "personal", "pct": 1.0}]
    after = use_json(items, reckoned("work", parts, {3: WRITTEN_ON_PERSONAL}), 3)
    assert after["spent"] == [{"side": "head", "account": "personal", "pct": 1.0, "assumed": False}]
    assert after["estimate"] == [{"side": "head", "account": "work", "pct": 10.0}, {"side": "children", "account": "work", "pct": 2.0}]
    assert after["left"] == [{"side": "head", "account": "work", "pct": 8.0}, {"side": "children", "account": "work", "pct": 2.0}]


def test_an_amount_that_cannot_be_turned_is_said_to_be_unknown_and_is_not_zero_or_the_old_number() -> None:
    items = tree(task(estimate_head_pct=5.0, estimate_children_pct=0.0))
    found = use_json(items, reckoned("work", stamps={3: WRITTEN_ON_PERSONAL}, weights={"personal": 2.0}), 3)
    assert [entry["pct"] for entry in found["estimate"]] == [None, 0.0]  # nothing is nothing in any account
    assert [entry["pct"] for entry in found["left"]] == [None, 0.0]


def test_a_closed_row_has_nothing_left_and_the_left_is_never_under_zero() -> None:
    items = tree(task(estimate_head_pct=1.0, state=State.DONE), task(estimate_head_pct=1.0))
    parts = {3: [used("personal", 0.2)], 4: [used("personal", 3.0)]}
    reckoning = reckoned("personal", parts)
    assert use_json(items, reckoning, 3)["left"] == [{"side": "head", "account": "personal", "pct": 0.0}]
    assert use_json(items, reckoning, 4)["left"] == [{"side": "head", "account": "personal", "pct": 0.0}]


def test_a_row_above_says_the_sum_of_the_leaves_by_side_and_account_and_a_row_with_no_value_says_none() -> None:
    items = tree(task(estimate_head_pct=1.0), task(estimate_head_pct=2.0), task())
    parts = {3: [used("personal", 0.5), used("work", 0.25)], 4: [used("personal", 0.5)]}
    found = use_json(items, reckoned("personal", parts), 2)
    assert found["estimate"] == [{"side": "head", "account": "personal", "pct": 3.0}]
    assert found["spent"] == [{"side": "head", "account": "personal", "pct": 1.0, "assumed": False},
                              {"side": "head", "account": "work", "pct": 0.25, "assumed": False}]
    assert found["left"] == [{"side": "head", "account": "personal", "pct": 1.875}]  # (1 - 0.5 - 0.25 x 1/2) + (2 - 0.5)
    assert use_json(items, reckoned("personal", parts), 1) == found
    assert use_json(items, reckoned("personal", parts), 5) is None


def test_a_row_the_operator_holds_has_no_estimate_in_any_account() -> None:
    items = tree(task(assignee="operator", estimate_head_pct=1.0))
    assert use_json(items, reckoned("personal"), 3) is None


def test_the_outlook_counts_what_was_used_on_the_day_and_account_it_was_used_and_what_is_left_by_the_due_day() -> None:
    items = tree(task(due="2026-12-20", estimate_head_pct=5.0, estimate_hours=2.0))
    reckoning = reckoned("work", {3: [used("personal", 1.0, day="2026-12-08"), used("personal", 9.0, day="2026-11-01")]},
                         {3: WRITTEN_ON_PERSONAL})
    found = figures_by_account(items, WEEK, reckoning, today=date(2026, 12, 9))
    assert found["personal"].actual == Amounts(1.0, 0.0, 0.0) and found["personal"].planned == Amounts()
    assert found["work"].planned == Amounts()  # the due day is past this window
    due_now = [*items[:2], items[2].with_changes(due="2026-12-10")]
    work = figures_by_account(due_now, WEEK, reckoning, today=date(2026, 12, 9))["work"]
    assert (work.planned, work.planned_open) == (Amounts(10.0, 0.0, 2.0), Amounts(0.0, 0.0, 2.0))  # 10 - 10 x 2/1, never under 0


def test_what_is_left_of_an_open_row_past_its_due_day_counts_in_the_window_of_today() -> None:
    items = tree(task(due="2026-12-01", estimate_head_pct=3.0), task(due="2026-12-01", estimate_head_pct=4.0, state=State.DONE))
    found = figures_by_account(items, WEEK, reckoned("personal"), today=date(2026, 12, 9))["personal"]
    assert found.planned_open == Amounts(3.0, 0.0, 0.0) and found.planned == Amounts(3.0, 0.0, 0.0)


def test_an_account_whose_amount_is_unknown_says_so() -> None:
    items = tree(task(due="2026-12-08", estimate_head_pct=5.0))
    reckoning = reckoned("work", stamps={3: WRITTEN_ON_PERSONAL}, weights={"personal": 2.0})
    assert figures_by_account(items, WEEK, reckoning)["work"].unknown


def test_replacing_one_measure_of_a_side_leaves_the_other_and_the_other_side() -> None:
    held = [SpentPart(HEAD, "personal", "home", "2026-12-08", pct=1.0, cost_per_pct=2.0, hours=1.0),
            SpentPart(CHILDREN, "work", "home", "2026-12-08", pct=2.0, cost_per_pct=1.0)]
    given = SpentPart(HEAD, "work", "home", "2026-12-09", pct=3.0, cost_per_pct=1.0, assumed=True)
    found = replaced(held, HEAD, "pct", [given])
    assert [(part.side, part.account, part.pct, part.hours) for part in found] == [
        (HEAD, "personal", None, 1.0), (CHILDREN, "work", 2.0, None), (HEAD, "work", 3.0, None)]
