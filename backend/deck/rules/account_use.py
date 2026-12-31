"""The amounts of a row said by account: what was estimated, what was used and what is left, on the side of the tab that
holds it and on the side of its child tabs. A % is a share of one account's 7-day window, so two accounts' % are never
added: an estimate written for one account is turned into the account that will pay for it now by what 1% of each window
costs, and where that cannot be said it is `None`, never 0 and never the number as it was. A row above others says the
sum of the lowest rows under it that hold a value.

Pure. Used by `doors/account_tables.py` (the rows of a book) and `rules/outlook_window.py`.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from backend.deck.item import ACTUAL_FIELDS, ESTIMATE_FIELDS, Item
from backend.deck.rules.spent_part import SIDES, SpentPart
from backend.deck.rules.totals import DIGITS
from backend.deck.vocabulary import CLOSED_STATES

_ALL_VALUES = ESTIMATE_FIELDS + ACTUAL_FIELDS

#: (side, account) → an amount
Key = tuple[str, "str | None"]


@dataclass(frozen=True, slots=True)
class Stamp:
    """The account an estimate was written for and the cost that made 1% of its window then. `provisional` says that the
    table used was not the one of the machine of the tab that wrote it, which had not been received yet."""

    account: str | None
    cost_per_pct: float | None
    provisional: bool = False


#: side → the stamp of its estimate
Stamps = Mapping[str, Stamp]


@dataclass(frozen=True, slots=True)
class MachineTable:
    """The accounts a machine gives: `accounts_of(tier)` → (head, child), `weight_of(account)` → the cost that makes 1% of
    that account's window, None when its yardstick does not say."""

    accounts_of: Callable[[str], "tuple[str | None, str | None]"]
    weight_of: Callable[[str], "float | None"]


@dataclass(frozen=True, slots=True)
class Reckoning:
    """What it takes to say the amounts of a book's rows by account: the table that speaks for each row (by its id), the
    parts each row has used and the stamps of its estimates."""

    table_of: Callable[["int | None"], MachineTable]
    parts: Mapping[int, Sequence[SpentPart]] = field(default_factory=dict)
    stamps: Mapping[int, Stamps] = field(default_factory=dict)


@dataclass
class AccountUse:
    """`spent` holds, beside the amount, whether any of it was assumed. None in `estimate` and `left` = cannot be turned
    into the account's %."""

    estimate: dict[Key, float | None] = field(default_factory=dict)
    spent: dict[Key, tuple[float, bool]] = field(default_factory=dict)
    left: dict[Key, float | None] = field(default_factory=dict)

    def add(self, other: AccountUse) -> None:
        for mine, theirs in ((self.estimate, other.estimate), (self.left, other.left)):
            for key, value in theirs.items():
                held = mine.get(key, 0.0)
                mine[key] = None if held is None or value is None else round(held + value, DIGITS)
        for key, (value, assumed) in other.spent.items():
            held, was_assumed = self.spent.get(key, (0.0, False))
            self.spent[key] = (round(held + value, DIGITS), was_assumed or assumed)

    def as_json(self) -> dict[str, list[dict[str, object]]] | None:
        """The `account_use` of a row; None for a row that holds no % at all."""
        if not (self.estimate or self.spent):
            return None
        return {"estimate": [{"side": side, "account": account, "pct": pct} for (side, account), pct in _sorted(self.estimate)],
                "spent": [{"side": side, "account": account, "pct": pct, "assumed": assumed}
                          for (side, account), (pct, assumed) in _sorted(self.spent)],
                "left": [{"side": side, "account": account, "pct": pct} for (side, account), pct in _sorted(self.left)]}


def converted(pct: float, written: Stamp | None, current: str | None, weight_of: Callable[[str], "float | None"]) -> float | None:
    """`pct`, written for `written`, as a % of the window of `current`; None when either weight is not known. A value with
    no stamp is taken as written for `current`."""
    if written is None or written.account == current or pct == 0:
        return pct
    weight = weight_of(current) if current is not None else None
    if written.cost_per_pct is None or weight is None:
        return None
    return round(pct * written.cost_per_pct / weight, DIGITS)


def use_of_row(item: Item, holder: str | None, reckoning: Reckoning) -> AccountUse:
    """The amounts of the row itself. `holder` is the tier that holds it: a row no tier holds (the operator's, or nobody's)
    has no estimate and nothing left in any account, only what was used on it."""
    use = AccountUse()
    parts = reckoning.parts.get(item.id or 0, ())
    for part in parts:
        if part.pct is not None:
            held, assumed = use.spent.get((part.side, part.account), (0.0, False))
            use.spent[(part.side, part.account)] = (round(held + part.pct, DIGITS), assumed or part.assumed)
    if holder is None:
        return use
    table = reckoning.table_of(item.id)
    stamps = reckoning.stamps.get(item.id or 0, {})
    for side, account in zip(SIDES, table.accounts_of(holder)):
        value = getattr(item, f"estimate_{side}_pct")
        if value is None:
            continue
        estimate = converted(value, stamps.get(side), account, table.weight_of)
        use.estimate[(side, account)] = estimate
        use.left[(side, account)] = _left(estimate, [part for part in parts if part.side == side], account, table,
                                          closed=item.state in CLOSED_STATES)
    return use


def _left(estimate: float | None, parts: Sequence[SpentPart], account: str | None, table: MachineTable, *, closed: bool) -> float | None:
    """The estimate less what was used, in the % of `account`, never under 0; 0 for a closed row."""
    if closed:
        return 0.0
    if estimate is None:
        return None
    for part in parts:
        if part.pct is None:
            continue
        used = converted(part.pct, Stamp(part.account, part.cost_per_pct), account, table.weight_of)
        if used is None:
            return None
        estimate -= used
    return round(max(0.0, estimate), DIGITS)


def holds_a_value(item: Item, reckoning: Reckoning) -> bool:
    return item.id in reckoning.parts or any(getattr(item, name) is not None for name in _ALL_VALUES)


def uses_of_rows(items: Sequence[Item], holder_of: Callable[[Item], "str | None"], reckoning: Reckoning,
                 wanted: "Sequence[Item] | None" = None) -> dict[int, AccountUse]:
    """The amounts of every row that holds a value or has one under it: its own, or else the sum of those under it. `wanted`
    names the rows asked for (every row when left out): only they and the rows under them are worked out."""
    children: dict[int, list[Item]] = {}
    for item in items:
        if item.parent_id is not None:
            children.setdefault(item.parent_id, []).append(item)
    found: dict[int, AccountUse] = {}
    seen: set[int] = set()

    def of(item: Item) -> AccountUse | None:
        if item.id in seen:
            return found.get(item.id or 0)
        seen.add(item.id or 0)
        below = [use for child in children.get(item.id or 0, []) if (use := of(child)) is not None]
        if below:
            total = AccountUse()
            for use in below:
                total.add(use)
        elif holds_a_value(item, reckoning):
            total = use_of_row(item, holder_of(item), reckoning)
        else:
            return None
        found[item.id or 0] = total
        return total

    for item in items if wanted is None else wanted:
        of(item)
    return found


def _sorted(amounts: Mapping[Key, object]) -> list[tuple[Key, object]]:
    return sorted(amounts.items(), key=lambda entry: (SIDES.index(entry[0][0]), entry[0][1] or ""))
