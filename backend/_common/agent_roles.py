"""What an agent of the configuration is for, judged from the configuration alone.

Read by the agents view (`routes/accounts.py`), the tabs of tiers (`tier_tabs/tier_tabs.py`), the language of a
tab's prose (`_common/state.py`), the rewriting of the old tier ids of Deck (`deck/doors/child_agent_tiers.py`), the
table of accounts by tier (`accounts/`) and the check of the settings at the start (`_common/config.py`).
"""
from __future__ import annotations

from collections.abc import Mapping


def child_agent_ids(agents: Mapping[str, dict]) -> set[str]:
    """The agents another agent names as its `child_agent`. An agent that names itself is not one of them."""
    return {cfg["child_agent"] for name, cfg in agents.items() if cfg.get("child_agent") not in (None, "", name)}


def parent_agent_ids(agents: Mapping[str, dict]) -> dict[str, str]:
    """For each child agent (one `child_agent_ids` names), the agent that names it. A child that two agents name has no parent to tell, and is left out."""
    named: dict[str, set[str]] = {}
    for name, cfg in agents.items():
        if cfg.get("child_agent") not in (None, "", name):
            named.setdefault(cfg["child_agent"], set()).add(name)
    return {child: next(iter(parents)) for child, parents in named.items() if len(parents) == 1}


def account_bindings(agents: object) -> tuple[dict[str, str], list[str]]:
    """The agents that take the account of another one (`account_with`): bound agent → the agent that owns the account,
    and one line for each `account_with` that cannot be used, which is then left out alone. A binding is one step: its
    owner is an agent of the configuration that is bound to none, and neither side is an agent of child tabs (a child
    tab takes the account of the agent that names it). The lines repeat no value, which may be anything."""
    if not isinstance(agents, dict):
        return {}, []
    usable = {name: cfg for name, cfg in agents.items() if isinstance(cfg, dict)}
    children = child_agent_ids(usable)
    bound: dict[str, str] = {}
    problems: list[str] = []
    for name, cfg in usable.items():
        if "account_with" not in cfg:
            continue
        owner = cfg["account_with"]
        why = None
        if name in children:
            why = "an agent of child tabs takes the account of the agent that names it"
        elif not isinstance(owner, str) or owner not in usable:
            why = "there is no agent of that id"
        elif owner == name:
            why = "an agent cannot be bound to itself"
        elif owner in children:
            why = "it names an agent of child tabs, which has no account of its own"
        elif "account_with" in usable[owner]:
            why = "it names an agent that is bound to another itself"
        if why is None:
            bound[name] = owner
        else:
            problems.append(f"agents.{name}.account_with: {why}")
    return bound, problems


def is_offered_for_new_tab(name: str, cfg: dict, child_ids: set[str]) -> bool:
    """Whether a person starts conversations with the agent: not one for child tabs, and not one a program asks."""
    return name not in child_ids and cfg.get("ask") is not True


def is_asked_by_program(name: str, cfg: dict, child_ids: set[str]) -> bool:
    """Whether the agent's tabs are there for a program to ask: one with `ask`, that opens no child tabs."""
    return name not in child_ids and cfg.get("ask") is True
