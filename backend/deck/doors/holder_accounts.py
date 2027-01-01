"""The two accounts the holder of a row works on: the one its head runs on and the one its children run on, by the table of accounts by tier. A side the
table leaves open runs on the default account, where a tab with no account of its own is. The one place Deck reads this: the outlook counts a row in the
windows of these accounts (`outlook.py`), a task shows them (`row_view.py`) and the actuals are scaled by them (`yardstick.py`). Reads the configuration.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from backend._common import config as _config
from backend.accounts.tier_account_settings import TierTable, read_table
from backend.deck.doors.tier_id import split_tier_id


@dataclass(frozen=True, slots=True)
class HolderAccounts:
    """The table of accounts by tier and the default account, read once."""

    table: TierTable
    default_account: str | None
    #: What `of` has answered of this reading, by holder: a book names the same few tiers on hundreds of rows.
    answered: dict[str | None, tuple[str | None, str | None]] = field(default_factory=dict, compare=False, repr=False)

    @classmethod
    def read(cls) -> HolderAccounts:
        return cls(read_table(), _config.default_account_id())

    def of(self, holder: str | None) -> tuple[str | None, str | None]:
        """The accounts (head, children) of the tier id `holder`; a holder that names no tier (the operator, a person, nobody) takes the table's default."""
        found = self.answered.get(holder)
        if found is None:
            parts = split_tier_id(holder) if holder else None
            agent_id, tier = parts if parts is not None else (None, None)
            accounts = self.table.for_tier(tier, agent_id)
            found = self.answered[holder] = (accounts.parent or self.default_account, accounts.child or self.default_account)
        return found

    def names(self) -> list[str]:
        """Every account the table gives (the default's, each row's, `only` applied, then each agent's), once each, in that order."""
        given = [name or self.default_account for accounts in self.table.resolved_accounts() for name in (accounts.parent, accounts.child)]
        return [name for name in dict.fromkeys(given) if name]
