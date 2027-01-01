"""The table of accounts by tier (`tier_accounts` of `config.json`): the account the tab of a tier belongs to, and the
account its child tabs start on.

    "tier_accounts": {
      "default": { "parent": "personal", "child": "personal" },
      "tiers": { "<mark>": { "label": "Company", "parent": "work", "child": "personal",
                             "hierarchy": true, "above": ["<mark>", ...],
                             "only": { "parent": "personal", "child": "work" } } },
      "agents": { "<agent id>": { "account": "work" } }
    }

A row is keyed by the mark of its tier (`tier_mark`), so that the path of a tier is written in no setting, answer or
log; `label` is the name the operator knows the row by. A row covers its tier and the tiers in its folder, and the
longest one wins. A tier no row covers takes the account of its agent (`agents`, below), else `default`. Without a `default`, a tab stays on the account it has and a
child starts on the default account. A row (or a `default`) that does not name accounts of the configuration is left
out; `problems` says why, and the settings doors refuse to write one.

A row with `hierarchy` true is a hierarchy: it is written for all the tiers in its folder at once (`plan_hierarchy_write`),
which removes the rows of single tiers inside it. `default` is always the hierarchy of the tiers no other hierarchy holds.
`above` is the marks of the tiers that hold the row's tier, written when the row is: a row is inside the hierarchy `H`
when the mark of `H` is in its `above`. A row written before `above` was kept has none; `known_above` (the marks of the
tiers the tabs work in) fills it, and where that cannot, the row counts as inside no hierarchy.

`only` (a row's and `default`'s) is the operator's one-stroke override for when one account has to carry everything: the
tabs of the tier belong to that account whatever `parent` and `child` say, and are never moved off it to a fallback.
`parent` and `child` stay as the values the row falls back to once `only` is taken off. A row (or `default`) is read raw
as `TierAccounts` and resolved with `only` applied as `ResolvedAccounts`: `TierTable.for_tier` returns the resolved one,
and only the settings screen, the writes and `cpc retier` read the raw rows. An `only` that cannot be used is left out
alone (the row stays); `problems` says why.

`agents` names an account for all the tiers of one agent that no row covers: the tab of such a tier and the children it
opens belong to it, ahead of `default`. It carries no `only`. Its keys are the agents that can own an account
(`account_owners`): an agent of child tabs takes the account of the agent that names it, and an agent bound to another
(`agents.<id>.account_with`) that of the other. The usable table holds the account of a bound agent as its own
(`TierTable.bound` says which those are). The rows and `default` do not speak for an agent a program asks; only the
account of the agent, or of the one it is bound to, does.

Reads the configuration in `read_table`; everything else is pure. Used by `tier_accounts.py`, by the settings screen's
backend (`settings/`) and by `routes/settings.py`.
"""
from __future__ import annotations

import copy
import hashlib
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TypeVar

import backend._common.config as config
from backend._common.agent_roles import account_bindings, child_agent_ids

#: How much of the sha256 of a tier's path names its row
MARK_LENGTH = 12
MARK = re.compile(rf"^[0-9a-f]{{{MARK_LENGTH}}}$")
#: The fields of `default` and of a row that name an account
ACCOUNT_FIELDS = ("parent", "child")
Row = TypeVar("Row")


@dataclass(frozen=True)
class OnlyAccounts:
    """The accounts a row keeps its tabs on whatever its `parent` and `child` say: the tab of the tier itself, and the
    child tabs it opens. None for a side that has no `only`."""

    parent: str | None = None
    child: str | None = None

    def to_dict(self) -> dict[str, str]:
        return {name: value for name in ACCOUNT_FIELDS if (value := getattr(self, name)) is not None}


@dataclass(frozen=True)
class TierAccounts:
    """The accounts of one tier as the row (or `default`) says them: the raw values, before `only`. `parent` is None when
    its tabs stay where they are; `label` is None for `default`. `hierarchy` is whether the row is written for the tiers
    in its folder as a whole; `above` the marks of the tiers that hold its tier, None for a row written before they were
    kept."""

    parent: str | None
    child: str | None
    label: str | None = None
    hierarchy: bool = False
    above: tuple[str, ...] | None = None
    only: OnlyAccounts = OnlyAccounts()

    def resolved(self) -> "ResolvedAccounts":
        """The accounts the tier gives its tabs, `only` applied."""
        return ResolvedAccounts(parent=self.only.parent or self.parent, child=self.only.child or self.child,
                                force_child=self.only.child, keep_on=self.only, label=self.label)


@dataclass(frozen=True)
class ResolvedAccounts:
    """What a tier gives its tabs, `only` applied: the account the tab of the tier belongs to (`parent`, None when it
    stays where it is) and the one its children start on (`child`). `force_child` is the `only` for children: it
    overrides what `tabs new --account` and the parent's own choice say. `keep_on` is where the tabs are kept: a tab
    that belongs to the account kept for its side is never moved off it to a fallback. `by_agent` is whether the accounts
    are those of the agent (`agents`), not of a row or `default`. Everything that reads what a tier names reads this, not
    the raw row."""

    parent: str | None
    child: str | None
    force_child: str | None
    keep_on: OnlyAccounts
    label: str | None = None
    by_agent: bool = False

    def kept_account(self, *, is_child: bool) -> str | None:
        """The account kept for a tab of this tier (a child or not), None when there is none."""
        return self.keep_on.child if is_child else self.keep_on.parent


@dataclass(frozen=True)
class TierTable:
    """The usable table: `default`, the rows by mark, as written (see `ResolvedAccounts` for what they give), and the
    account of each agent that has one. `bound` is the agents of `agents` whose account is the one of the agent they
    are bound to (bound agent → that agent): the settings write none for them."""

    default: TierAccounts
    rows: dict[str, TierAccounts] = field(default_factory=dict)
    agents: dict[str, str] = field(default_factory=dict)
    bound: dict[str, str] = field(default_factory=dict)

    def for_tier(self, tier: str | None, agent_id: str | None = None) -> ResolvedAccounts:
        """The accounts of `tier` for a tab of the agent `agent_id`, `only` applied: the row of the longest folder that
        holds it, else the agent's account, else `default` (the last two also for a tier that is not known)."""
        row = row_of_tier(self.rows, tier)
        if row is not None:
            return row.resolved()
        account = self.agents.get(agent_id) if agent_id is not None else None
        return self.default.resolved() if account is None else _of_agent(account)

    def resolved_accounts(self) -> list[ResolvedAccounts]:
        """What `default`, each row and each agent's account give, `default` first."""
        return [*(entry.resolved() for entry in (self.default, *self.rows.values())),
                *(_of_agent(account) for account in self.agents.values())]


def _of_agent(account: str) -> ResolvedAccounts:
    """What the account of an agent gives its tabs."""
    return ResolvedAccounts(parent=account, child=account, force_child=None, keep_on=OnlyAccounts(), by_agent=True)


def account_owners(agents: object) -> list[str]:
    """The agents of the configuration's `agents` that can have an account of their own, in its order: every one but
    those of child tabs (they take the account of the agent that names them) and those bound to another
    (`account_with`)."""
    if not isinstance(agents, dict):
        return []
    usable = {name: entry for name, entry in agents.items() if isinstance(entry, dict)}
    taken = child_agent_ids(usable) | account_bindings(usable)[0].keys()
    return [name for name in usable if name not in taken]


def switchable_agents(agents: object) -> list[str]:
    """The agents the operator can switch at once: the ones that can have an account and that the configuration names
    with `account_switch: true`."""
    return [name for name in account_owners(agents) if agents[name].get("account_switch") is True]


def _agent_problem(agent_id: str, entry: object, owners: Collection[str], accounts: Collection[str]) -> str | None:
    """Why an entry of `agents` cannot be used, None when it can."""
    if agent_id not in owners:
        return ("there is no agent of that id that can have an account (one of child tabs takes its parent's, one with "
                "`account_with` that agent's)")
    if not isinstance(entry, dict) or set(entry) != {"account"}:
        return "it must be an object of `account` only"
    if entry["account"] not in accounts:
        return f"`account` must be one of the accounts ({', '.join(sorted(accounts))}), got {entry['account']!r}"
    return None


def _agents_of(raw: dict, settings: dict, accounts: Collection[str]) -> dict[str, str]:
    """The usable entries of `agents`: agent id → account."""
    entries = raw.get("agents")
    owners = account_owners(settings.get("agents"))
    return {agent_id: entry["account"] for agent_id, entry in (entries.items() if isinstance(entries, dict) else ())
            if _agent_problem(agent_id, entry, owners, accounts) is None}


def tier_mark(tier: str) -> str:
    """The key of a tier's row: the first hex digits of the sha256 of the tier's path."""
    return hashlib.sha256(tier.encode("utf-8")).hexdigest()[:MARK_LENGTH]


def tiers_holding(tier: str | None) -> list[str]:
    """`tier` and the tiers whose folder holds it, the nearest first (`tiers/P/tiers/S`, then `tiers/P`).
    `normal` is a tier of its own and holds no project."""
    if not tier:
        return []
    parts = tier.split("/")
    return [tier] + ["/".join(parts[:end]) for end in range(len(parts) - 2, 1, -2)]


def row_of_tier(rows: Mapping[str, Row], tier: str | None) -> Row | None:
    """The row of a table keyed by tier marks that covers `tier`: its own, else that of the nearest tier above it that
    has one; None when no row covers it."""
    marks = (tier_mark(holding) for holding in tiers_holding(tier))
    return next((rows[mark] for mark in marks if mark in rows), None)


def _entry_problem(entry: object, accounts: Collection[str], *, labelled: bool) -> str | None:
    """Why a row (`labelled`) or `default` cannot be used, None when it can. Names no tier."""
    if not isinstance(entry, dict):
        return "it is not an object"
    if labelled and not (isinstance(entry.get("label"), str) and entry["label"].strip()):
        return "it needs a `label`"
    for name in ACCOUNT_FIELDS:
        if entry.get(name) not in accounts:
            return f"`{name}` must be one of the accounts ({', '.join(sorted(accounts))}), got {entry.get(name)!r}"
    if labelled and not isinstance(entry.get("hierarchy", False), bool):
        return "`hierarchy` must be true or false"
    if labelled and not is_marks(entry.get("above", [])):
        return f"`above` must be a list of the {MARK_LENGTH} hex digits of a tier's mark"
    return None


def _only_problem(entry: dict, accounts: Collection[str]) -> str | None:
    """Why the `only` of a row (or `default`) cannot be used, None when it can or there is none. Names no tier."""
    only = entry.get("only")
    if only is None or only == {}:
        return None
    if not isinstance(only, dict) or set(only) - set(ACCOUNT_FIELDS):
        return "`only` must be an object of `parent` and `child` only"
    for name, value in only.items():
        if value not in accounts:
            return f"`only.{name}` must be one of the accounts ({', '.join(sorted(accounts))}), got {value!r}"
    return None


def _only_of(entry: dict, accounts: Collection[str]) -> OnlyAccounts:
    """The `only` of an entry that is otherwise usable; no `only` when it cannot be used."""
    if _only_problem(entry, accounts) is not None or not isinstance(entry.get("only"), dict):
        return OnlyAccounts()
    return OnlyAccounts(**{name: entry["only"].get(name) for name in ACCOUNT_FIELDS})


def drop_empty_only(settings: dict) -> None:
    """Take an `only` that has no side left (`{}`) out of `default` and of the rows of `settings`, in place: taking off
    the last side leaves nothing to keep."""
    table = settings.get("tier_accounts")
    if not isinstance(table, dict):
        return
    rows = table.get("tiers")
    entries = [table.get("default"), *(rows.values() if isinstance(rows, dict) else ())]
    for entry in entries:
        if isinstance(entry, dict) and entry.get("only") == {}:
            del entry["only"]


def is_marks(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and MARK.match(item) for item in value)


def _accounts_of(settings: dict) -> Collection[str]:
    accounts = settings.get("accounts")
    return list(accounts) if isinstance(accounts, dict) and accounts else ["personal"]


def problems(settings: dict) -> list[str]:
    """One line for each part of the `tier_accounts` of `settings`, and of the bindings of its agents (`account_with`),
    that cannot be used."""
    found = account_bindings(settings.get("agents"))[1]
    table = settings.get("tier_accounts")
    if table is None:
        return found
    if not isinstance(table, dict):
        return [*found, "tier_accounts: it is not an object"]
    accounts = _accounts_of(settings)
    default = table.get("default")
    if default is not None and (why := _entry_problem(default, accounts, labelled=False)):
        found.append(f"tier_accounts.default: {why}")
    elif default is not None and (why := _only_problem(default, accounts)):
        found.append(f"tier_accounts.default: {why}")
    rows = table.get("tiers")
    for key, row in (rows.items() if isinstance(rows, dict) else ()):
        # a key that is not a mark may be a tier's path, so it is not repeated
        name = f"tier_accounts.tiers.{key}" if MARK.match(str(key)) else "tier_accounts.tiers"
        if not MARK.match(str(key)):
            found.append(f"{name}: a row is keyed by the {MARK_LENGTH} hex digits of its tier's mark")
        elif why := _entry_problem(row, accounts, labelled=True) or _only_problem(row, accounts):
            found.append(f"{name}: {why}")
    entries = table.get("agents")
    if entries is not None and not isinstance(entries, dict):
        found.append("tier_accounts.agents: it is not an object")
        return found
    owners = account_owners(settings.get("agents"))
    for agent_id, entry in (entries or {}).items():
        if why := _agent_problem(agent_id, entry, owners, accounts):
            # a key with a separator may be a tier's path, so it is not repeated
            name = "tier_accounts.agents" if "/" in str(agent_id) else f"tier_accounts.agents.{agent_id}"
            found.append(f"{name}: {why}")
    return found


def parse_table(settings: dict, default_account: str | None) -> TierTable:
    """The usable table of `settings`; `default_account` is where a child starts when nothing else names an account."""
    raw = settings.get("tier_accounts")
    raw = raw if isinstance(raw, dict) else {}
    accounts = _accounts_of(settings)
    entry = raw.get("default")
    if entry is not None and _entry_problem(entry, accounts, labelled=False) is None:
        default = TierAccounts(parent=entry["parent"], child=entry["child"], only=_only_of(entry, accounts))
    else:
        default = TierAccounts(parent=None, child=default_account)
    rows = raw.get("tiers")
    usable = {key: TierAccounts(parent=row["parent"], child=row["child"], label=row["label"],
                                hierarchy=row.get("hierarchy", False),
                                above=tuple(row["above"]) if "above" in row else None,
                                only=_only_of(row, accounts))
              for key, row in (rows.items() if isinstance(rows, dict) else ())
              if MARK.match(str(key)) and _entry_problem(row, accounts, labelled=True) is None}
    owned = _agents_of(raw, settings, accounts)
    bound = {name: owner for name, owner in account_bindings(settings.get("agents"))[0].items() if owner in owned}
    return TierTable(default=default, rows=usable, agents={**owned, **{name: owned[owner] for name, owner in bound.items()}},
                     bound=bound)


def above_marks(tier: str) -> tuple[str, ...]:
    """The marks of the tiers that hold `tier`, the nearest first (its own is not among them)."""
    return tuple(tier_mark(holding) for holding in tiers_holding(tier)[1:])


def known_above(tiers: Iterable[str | None]) -> dict[str, tuple[str, ...]]:
    """For each of `tiers` (the tiers the tabs work in) and each tier that holds one: its mark → the marks of the tiers
    that hold it. A row whose mark is not here cannot be told its `above`."""
    found: dict[str, tuple[str, ...]] = {}
    for tier in tiers:
        for holding in tiers_holding(tier):
            found[tier_mark(holding)] = above_marks(holding)
    return found


def _above_of(mark: str, row: TierAccounts, known: Mapping[str, tuple[str, ...]]) -> tuple[str, ...]:
    """The marks of the tiers above a row's tier: the row's own, else what `known` tells, else none (so the row is inside
    no hierarchy)."""
    return row.above if row.above is not None else known.get(mark, ())


def with_above(update: dict, table: TierTable, known: Mapping[str, tuple[str, ...]]) -> dict:
    """`update` of the table with the `above` of each row it writes, and of each row the table holds without one, as far as
    `known` tells. `update` is not changed."""
    accounts = update.get("tier_accounts")
    if not isinstance(accounts, dict) or ("tiers" in accounts and not isinstance(accounts["tiers"], dict)):
        return update
    tiers = accounts.get("tiers", {})
    removed = {mark for mark, row in tiers.items() if row is None}
    written = {mark: row for mark, row in tiers.items() if isinstance(row, dict)}
    unfilled = {mark for mark, row in table.rows.items() if row.above is None} - removed
    added = {mark: {**written.get(mark, {}), "above": list(known[mark])}
             for mark in {*written, *unfilled} if mark in known and "above" not in written.get(mark, {})}
    if not added:
        return update
    result = copy.deepcopy(update)
    result["tier_accounts"]["tiers"] = {**tiers, **added}
    return result


def _only_update(only: Mapping[str, str | None] | None) -> dict:
    """The `only` part of a write: the sides it names, each an account or None (= take it off); nothing when it names
    none."""
    named = {name: only[name] for name in ACCOUNT_FIELDS if only and name in only}
    return {"only": named} if named else {}


@dataclass(frozen=True)
class HierarchyWrite:
    """The update that writes a hierarchy as a whole, and how many rows of single tiers it removes."""

    update: dict
    removed_count: int


def plan_hierarchy_write(table: TierTable, target: str | None, *, parent: str, child: str, label: str | None,
                         known: Mapping[str, tuple[str, ...]],
                         only: Mapping[str, str | None] | None = None) -> HierarchyWrite:
    """The update that gives the tiers of a hierarchy `parent` and `child`: the hierarchy's own row (`target` is its
    mark; `label` is kept when None), and the removal of the rows of single tiers inside it. `target` None is the
    `default`: the rows of single tiers that no hierarchy holds are removed. A row that is a hierarchy itself stays,
    whatever it is inside. `only` names the sides of `only` the write sets (an account) or takes off (None); a side it
    leaves out stays as the row has it."""
    rows = table.rows
    if target is None:
        held_by = {mark for mark, row in rows.items() if row.hierarchy}
        gone = [mark for mark, row in rows.items()
                if not row.hierarchy and not held_by.intersection(_above_of(mark, row, known))]
        update: dict = {"tier_accounts": {"default": {"parent": parent, "child": child, **_only_update(only)}}}
        tiers: dict = {}
    else:
        gone = [mark for mark, row in rows.items()
                if mark != target and not row.hierarchy and target in _above_of(mark, row, known)]
        own = {"parent": parent, "child": child, "hierarchy": True, **({"label": label} if label else {}),
               **_only_update(only)}
        update, tiers = {"tier_accounts": {}}, {target: own}
    tiers.update({mark: None for mark in gone})
    if tiers:
        update["tier_accounts"]["tiers"] = tiers
    return HierarchyWrite(update, len(gone))


def read_table() -> TierTable:
    """The usable table of the client's configuration."""
    return parse_table(config.get_config(), config.default_account_id())
