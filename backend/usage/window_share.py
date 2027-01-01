"""What answers cost said as a % of the 7-day windows of the accounts that paid: the USD of each account by what makes 1%
of that account's window. Pure. Used by `child_watch/usage_sensors.py`, `tickets/ticket_tally_line.py` and, for the
choice of the account alone, `deck/doors/spent_count.py`.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from typing import NamedTuple


class WindowShare(NamedTuple):
    """`pct` is None when the window of `lacking`, an account that paid, cannot be weighed, or when no account can be
    named at all. Of the answers whose account is not told, `stood_in` are in `pct` by the weight of the account given to
    stand in, and `left_out` are in it not at all."""

    pct: float | None
    stood_in: int = 0
    left_out: int = 0
    lacking: str | None = None


def paid_by(accounts: Sequence[str], preferred: str | None) -> str | None:
    """The account to weigh an answer by, of those it may be counted for (more than one where they are one login):
    `preferred` when it is one of them, else the first; None when there is none."""
    if preferred is not None and preferred in accounts:
        return preferred
    return accounts[0] if accounts else None


def share_of_windows(uses: Iterable[tuple[float, Sequence[str]]], stand_in: str | None,
                     weight_of: Callable[[str], "float | None"]) -> WindowShare:
    """The share of `uses`, the (USD, accounts it may be counted for) of each answer. `stand_in` is the account whose
    weight takes an answer no account is told for; None leaves such answers out."""
    usd: dict[str, float] = defaultdict(float)
    stood_in = left_out = 0
    for cost, accounts in uses:
        if not cost:
            continue
        account = paid_by(accounts, stand_in)
        if account is None:
            if stand_in is None:
                left_out += 1
                continue
            account, stood_in = stand_in, stood_in + 1
        usd[account] += cost
    if not usd:
        # nothing was used: 0 of the window it would have come out of, unless that cannot be weighed either
        usd = {stand_in: 0.0} if stand_in is not None and not left_out else {}
    if not usd:
        return WindowShare(None, stood_in, left_out)
    pct = 0.0
    for account, cost in usd.items():
        weight = weight_of(account)
        if weight is None:
            return WindowShare(None, stood_in, left_out, account)
        pct += cost / weight
    return WindowShare(pct, stood_in, left_out)
