"""The yardstick of the accounts as Deck reads it: how much of the usage records' cost (dollars) makes 1% of an account's 7-day window (the
file `usage_yardstick` names), for the two accounts of the tier that holds a row, the one its head runs on and the one its children run on.
The two accounts are those `doors/holder_accounts.py` gives, as for the outlook. A scale that cannot be read is
`None`, never a guess. A tab of another machine writes by that machine's table and weights, as last received
(`store/peer_account_tables.py`); until one has been received this machine's stand in, and the scales say so. An account
this machine's file says nothing of is weighed as the machine that does last said (an account two machines run is one
window). Reads the configuration, the yardstick file and what was received. Given to the files that are opened
(`doors/open_books.py`, `loops.py`) for the steps that need it and for the stamps and parts written with a row, and used by
`doors/actual_fill.py`, `doors/account_tables.py`, `doors/peer_accounts.py`, `child_watch/usage_sensors.py` and
`tickets/ticket_tally_line.py`.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping

from backend._common import config as _config
from backend.accounts.tier_account_settings import TierAccounts, TierTable
from backend.deck.doors.holder_accounts import HolderAccounts
from backend.deck.doors.notice_relay.notice_route import remote_tab_of
from backend.deck.rules.peer_table import PeerTable
from backend.deck.store import peer_account_tables
from backend.deck.store.scale import RowScales, Scale
from backend.usage.record_cost import load_usd_per_percent as load_cost_per_pct


class Yardstick:
    """The table of accounts by tier and the yardstick of one machine, read once; `scales_of(holder)` gives the two scales
    of a holder. `others` are the tables received from the machines `peers` names."""

    def __init__(self, accounts: HolderAccounts, path: str, machine: str = "", *, weights: Mapping[str, float] | None = None,
                 peers: Collection[str] = (), others: Mapping[str, PeerTable] | None = None) -> None:
        self.accounts = accounts
        self._path = path
        self.machine = machine
        self.peers = tuple(peers)
        self.others = dict(others or {})
        self._given = weights
        self._weights: dict[str, float | None] = {}

    @classmethod
    def read(cls) -> Yardstick:
        peers = tuple(_config.AGENT_MESSAGE_PEERS)
        return cls(HolderAccounts.read(), _config.USAGE_YARDSTICK_PATH, _config.MACHINE_NAME, peers=peers,
                   others=peer_account_tables.read() if peers else {})

    def machine_of(self, writer: str | None) -> str | None:
        """The other machine the tab `writer` is on; None for a tab of this one."""
        found = remote_tab_of(writer or "", self.peers)
        return None if found is None or found[0] == self.machine else found[0]

    def of_machine(self, machine: str | None) -> Yardstick:
        """The yardstick that speaks for `machine` (None: this one): the received one, or else this one standing in."""
        table = self.others.get(machine) if machine is not None else None
        if table is None:
            return self
        rows = {mark: TierAccounts(*pair) for mark, pair in table.rows.items()}
        accounts = HolderAccounts(TierTable(TierAccounts(*table.default), rows), None)
        return Yardstick(accounts, "", machine, weights=table.weights)

    def scales_of(self, holder: str | None, writer: str | None = None) -> RowScales:
        """The scales of the tier id `holder` (a holder that names no tier, the operator, a person or nobody, takes the
        default), by the machine of the tab `writer`."""
        machine = self.machine_of(writer)
        spoken = self.of_machine(machine)
        head, child = spoken.accounts_of(holder)
        return RowScales(spoken._scale(head), spoken._scale(child), machine or self.machine,
                         provisional=machine is not None and machine not in self.others)

    def accounts_of(self, holder: str | None) -> tuple[str | None, str | None]:
        """The accounts (head, children) of the tier id `holder`."""
        return self.accounts.of(holder)

    def weight_of(self, account: str) -> float | None:
        """The cost that makes 1% of the window of `account`: this yardstick's, else that of the table received last from
        a machine that says one; None when neither does."""
        found = self.own_weight_of(account)
        if found is not None or self._given is not None:
            return found
        told = [table for table in self.others.values() if account in table.weights]
        return max(told, key=lambda table: table.received_at).weights[account] if told else None

    def own_weight_of(self, account: str) -> float | None:
        """`weight_of` by this yardstick alone: what this machine tells the others."""
        if self._given is not None:
            return self._given.get(account)
        if account not in self._weights:
            self._weights[account] = load_cost_per_pct(self._path, account)
        return self._weights[account]

    def _scale(self, account: str | None) -> Scale:
        return Scale(account, self.weight_of(account) if account else None, self._path)
