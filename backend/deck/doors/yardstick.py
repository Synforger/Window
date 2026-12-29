"""The yardstick of the accounts as Deck reads it: how much of the usage records' cost (dollars) makes 1% of an account's 7-day window (the
file `usage_yardstick` names), for the two accounts of the tier that holds a row, the one its head runs on and the one its children run on.
The two accounts are those `doors/holder_accounts.py` gives, as for the outlook. A scale that cannot be read is
`None`, never a guess. Reads the configuration and the yardstick file. Given to the files that are opened (`doors/open_books.py`,
`loops.py`) for the step that turns dollars into % and used by `doors/actual_fill.py`.
"""
from __future__ import annotations

from backend._common import config as _config
from backend.deck.doors.holder_accounts import HolderAccounts
from backend.deck.store.scale import RowScales, Scale
from backend.usage.record_cost import load_usd_per_percent as load_cost_per_pct


class Yardstick:
    """The table of accounts by tier and the yardstick file, read once; `scales_of(holder)` gives the two scales of a holder."""

    def __init__(self, accounts: HolderAccounts, path: str) -> None:
        self._accounts = accounts
        self._path = path

    @classmethod
    def read(cls) -> Yardstick:
        return cls(HolderAccounts.read(), _config.USAGE_YARDSTICK_PATH)

    def scales_of(self, holder: str | None) -> RowScales:
        """The scales of the tier id `holder`; a holder that names no tier (the operator, a person, nobody) takes the default."""
        head, child = self._accounts.of(holder)
        return RowScales(self._scale(head), self._scale(child))

    def _scale(self, account: str | None) -> Scale:
        return Scale(account, load_cost_per_pct(self._path, account) if account else None, self._path)
