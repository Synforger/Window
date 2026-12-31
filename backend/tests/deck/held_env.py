"""A tab of `deck_env` that the account hold keeps asleep, for the tests of the notices that wait for it: the hold's own judgement (`hold_mail.no_account_clear`)
over two accounts and a log of usage that the test writes. A test file takes the fixture with `from backend.tests.deck.held_env import hold  # noqa: F401`, after
the fixtures that write the configuration (the accounts are put over what the configuration holds then)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend._common.state import SleepMark
from backend.account_hold import hold_mail
from backend.tests.account_hold.conftest import accounts, usage_row
from backend.tests.limit_samples import use_accounts


@pytest.fixture
def hold(deck_env, monkeypatch) -> SimpleNamespace:
    """`hold.stop(tab_id)` puts the tab to sleep on `personal` with that account at its line (every other tab runs on `work`, which holds nothing);
    `hold.lift()` brings the account under its line again, the tab still asleep."""
    use_accounts(monkeypatch, accounts())
    rows = [usage_row(seven=10)]
    monkeypatch.setattr(hold_mail, "read_all_rate_limits_tail", lambda: rows)

    def stop(tab_id: str) -> None:
        for other_id, meta in deck_env.tabs.items():
            meta.account_id = "personal" if other_id == tab_id else "work"
        deck_env.tabs[tab_id].sleep = SleepMark(claude_sid="c1", record="/record.jsonl", slept_at=1)
        rows[:] = [usage_row(seven=90)]

    def lift() -> None:
        rows[:] = [usage_row(seven=10)]

    return SimpleNamespace(stop=stop, lift=lift)
