"""What a 7-day window of an account holds: the leaves due in it, by the account of the tier that holds them, with the head's
dollars and the hours going to the head account and the children's dollars to the child account."""
from __future__ import annotations

from datetime import date, datetime

from backend.deck.doors.outlook import read_outlook
from backend.deck.item import Item
from backend.deck.rules.account_use import MachineTable, Reckoning
from backend.deck.rules.outlook_window import Window, figures_by_account
from backend.deck.rules.spent_part import HEAD, JAPAN, SpentPart
from backend.deck.rules.totals import Amounts
from backend.deck.vocabulary import State
from backend.tests.deck.builders import goal, project, task

WINDOWS = {"personal": Window(date(2026, 12, 5), date(2026, 12, 12)), "work": Window(date(2026, 12, 7), date(2026, 12, 14))}


def accounts_of(tier: str) -> tuple[str | None, str | None]:
    return {"alpha": ("personal", "personal"), "beta": ("work", "personal")}.get(tier, (None, None))


def reckoned(of=accounts_of, parts=None) -> Reckoning:
    table = MachineTable(of, {"personal": 1.0, "work": 1.0}.get)
    return Reckoning(lambda _item_id: table, parts or {})


def tree(*leaves: Item) -> list[Item]:
    return [goal().with_changes(id=1), project().with_changes(id=2, owner="alpha"),
            *(leaf.with_changes(id=3 + number, parent_id=2) for number, leaf in enumerate(leaves))]


def test_a_leaf_is_counted_in_the_window_its_due_falls_in_for_the_account_of_its_holder() -> None:
    items = tree(task(due="2026-12-08", estimate_head_pct=2.0, estimate_children_pct=5.0, estimate_hours=3.0))
    found = figures_by_account(items, WINDOWS, reckoned())
    assert found["personal"].planned == Amounts(2.0, 5.0, 3.0) and found["personal"].rows == 1
    assert found["work"].rows == 0


def test_the_head_goes_to_the_head_account_and_the_children_to_the_child_account() -> None:
    items = tree(task(assignee="beta", due="2026-12-08", estimate_head_pct=2.0, estimate_children_pct=5.0, estimate_hours=3.0))
    found = figures_by_account(items, WINDOWS, reckoned())
    assert found["work"].planned == Amounts(2.0, 0.0, 3.0)
    assert found["personal"].planned == Amounts(0.0, 5.0, 0.0)


def test_a_window_is_half_open_so_the_day_it_resets_belongs_to_the_next_one() -> None:
    items = tree(task(due="2026-12-12", estimate_hours=1.0), task(due="2026-12-05", estimate_hours=2.0), task(due="2026-12-04", estimate_hours=4.0))
    assert figures_by_account(items, WINDOWS, reckoned())["personal"].planned.hours == 2.0


def test_a_leaf_with_no_due_takes_the_due_of_the_row_above() -> None:
    items = tree(task(due=None, estimate_hours=1.0), task(due=None, estimate_hours=2.0))
    items[1] = items[1].with_changes(due="2026-12-08")
    found = figures_by_account(items, WINDOWS, reckoned())["personal"]
    assert found.planned.hours == 3.0 and found.rows == 2


def test_what_is_done_is_planned_and_spent_but_not_still_to_spend_and_a_cancelled_row_counts_for_nothing() -> None:
    used = {3: [SpentPart(HEAD, "personal", "home", "2026-12-08", hours=3.0)]}
    items = tree(task(due="2026-12-08", estimate_hours=4.0, actual_hours=3.0, state=State.DONE),
                 task(due="2026-12-09", estimate_hours=2.0),
                 task(due="2026-12-09", estimate_hours=8.0, state=State.CANCELLED))
    found = figures_by_account(items, WINDOWS, reckoned(parts=used))["personal"]
    assert (found.planned.hours, found.planned_open.hours, found.actual.hours) == (6.0, 2.0, 3.0)


def test_a_leaf_of_a_tier_with_no_account_or_with_no_holder_counts_in_no_window() -> None:
    items = tree(task(assignee="nobody", due="2026-12-08", estimate_hours=1.0),
                 task(assignee="operator", due="2026-12-08", estimate_hours=1.0))
    assert all(part.rows == 0 for part in figures_by_account(items, WINDOWS, reckoned()).values())


def test_the_outlook_gives_each_accounts_window_what_is_left_and_whether_the_plan_is_over_it(monkeypatch) -> None:
    from backend.accounts.tier_account_settings import TierAccounts, TierTable
    from backend.deck.doors import holder_accounts, outlook
    from backend.deck.sample.sample_deck import open_sample

    monkeypatch.setattr(holder_accounts, "read_table", lambda: TierTable(TierAccounts("personal", "personal")))
    end = 1_797_000_000
    monkeypatch.setattr(outlook, "read_all_rate_limits_tail", lambda: [
        {"account_id": "personal", "seven_day_pct": 60, "seven_day_resets_at": end}])
    database, rows = open_sample()
    database.close()
    # an empty book still answers: the account, its window and what is left
    from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
    with DeckDatabase.open(MEMORY_PATH) as empty:
        answer = read_outlook([("personal", empty)], date(2026, 12, 12))
    (entry,) = answer["accounts"]
    assert entry["account"] == "personal" and entry["used_pct"] == 60 and entry["remaining_pct"] == 40
    assert "usd_per_pct" not in entry and entry["window_end"].startswith("2026-")
    assert entry["planned"] == {"head_pct": 0.0, "children_pct": 0.0, "hours": 0.0, "pct": 0.0} and entry["over"] is False
    assert rows.goal


def test_the_outlook_names_the_accounts_the_table_gives_with_only_applied_and_not_the_values_it_hides() -> None:
    from backend.accounts.tier_account_settings import OnlyAccounts, TierAccounts, TierTable
    from backend.deck.doors.holder_accounts import HolderAccounts

    table = TierTable(TierAccounts("personal", "personal"),
                      {"a" * 12: TierAccounts("work", "personal", "L", only=OnlyAccounts(parent="personal", child="work"))})
    assert HolderAccounts(table, None).names() == ["personal", "work"]
    only_work = TierTable(TierAccounts("personal", "personal"),
                          {"a" * 12: TierAccounts("personal", "personal", "L", only=OnlyAccounts("work", "work"))})
    assert HolderAccounts(only_work, None).names() == ["personal", "work"]
    hidden = TierTable(TierAccounts("work", "work", only=OnlyAccounts("personal", "personal")))
    assert HolderAccounts(hidden, None).names() == ["personal"]                              # work is given to no tab
    assert HolderAccounts(only_work, None).of("agent:tiers/X") == ("personal", "personal")


def test_a_side_the_table_leaves_open_is_counted_for_the_default_account() -> None:
    from backend.accounts.tier_account_settings import TierAccounts, TierTable
    from backend.deck.doors.holder_accounts import HolderAccounts

    accounts = HolderAccounts(TierTable(TierAccounts(None, "work")), "personal")
    assert accounts.of("agent:tiers/X") == ("personal", "work") and accounts.names() == ["personal", "work"]
    row = task(assignee="agent:tiers/X", due="2026-12-08", estimate_head_pct=0.3, estimate_children_pct=0.7, estimate_hours=1.0)
    counted = figures_by_account(tree(row), {**WINDOWS, "personal": next(iter(WINDOWS.values()))}, reckoned(accounts.of))
    assert counted["personal"].planned.head_pct == 0.3 and counted["personal"].planned.hours == 1.0


def test_what_was_used_on_the_day_a_window_resets_is_in_it_only_from_the_hour_of_the_reset() -> None:
    window = Window(date(2026, 12, 5), date(2026, 12, 12), datetime(2026, 12, 5, 18, tzinfo=JAPAN), datetime(2026, 12, 12, 18, tzinfo=JAPAN))
    used = [SpentPart(HEAD, "personal", "home", day, pct=pct, hour=hour)
            for day, hour, pct in (("2026-12-05", 17, 1.0), ("2026-12-05", 18, 2.0), ("2026-12-12", 17, 4.0), ("2026-12-12", 18, 8.0),
                                   ("2026-12-05", None, 16.0), ("2026-12-12", None, 32.0))]
    found = figures_by_account(tree(task(due="2026-12-08", estimate_hours=1.0)), {"personal": window}, reckoned(parts={3: used}))
    assert found["personal"].actual.head_pct == 2.0 + 4.0 + 16.0
