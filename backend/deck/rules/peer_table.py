"""The table of accounts by tier of another machine, as it gives it and as it is kept here: the accounts of its default and
of each row by the mark of the tier (no path, label or title), what makes 1% of each account's window there, and when each
window resets.

Pure. Made by `doors/peer_accounts.py`, kept by `store/peer_account_tables.py`, read by `doors/yardstick.py`.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

#: The accounts of a tier: (the one its tab runs on, the one its child tabs run on)
Pair = tuple["str | None", "str | None"]


@dataclass(frozen=True)
class PeerTable:
    received_at: str
    default: Pair
    rows: Mapping[str, Pair]
    weights: Mapping[str, float]
    resets: Mapping[str, float]

    def as_json(self) -> dict[str, object]:
        """What crosses between the machines (the time of receipt is the receiver's own)."""
        def sides(pair: Pair) -> dict[str, str | None]:
            return {"parent": pair[0], "child": pair[1]}

        return {"default": sides(self.default), "rows": {mark: sides(pair) for mark, pair in self.rows.items()},
                "weights": dict(self.weights), "resets": dict(self.resets)}

    @classmethod
    def from_json(cls, body: object, received_at: str) -> PeerTable | None:
        """The table `as_json` wrote, or None for a body that is not one."""
        if not isinstance(body, dict):
            return None
        default, rows = _pair(body.get("default")), body.get("rows")
        weights, resets = _numbers(body.get("weights")), _numbers(body.get("resets"))
        if default is None or not isinstance(rows, dict) or weights is None or resets is None:
            return None
        pairs = {str(mark): _pair(sides) for mark, sides in rows.items()}
        if any(pair is None for pair in pairs.values()):
            return None
        return cls(received_at, default, pairs, weights, resets)


def _pair(sides: object) -> Pair | None:
    if not isinstance(sides, dict):
        return None
    pair = sides.get("parent"), sides.get("child")
    return pair if all(account is None or isinstance(account, str) for account in pair) else None


def _numbers(found: object) -> dict[str, float] | None:
    if not isinstance(found, dict) or not all(isinstance(value, (int, float)) and value > 0 for value in found.values()):
        return None
    return {str(name): float(value) for name, value in found.items()}
