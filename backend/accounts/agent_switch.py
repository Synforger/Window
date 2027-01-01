"""Writes that every tab of one or more agents belongs to an account, after the table of accounts by tier has been
written with that account for them (`tier_accounts.agents`), and says which of them are to be moved at once
(`switch_mover.py`). The choices made before the switch give way: the account a child was named (`tabs new --account`)
and the one a tab chose for its children are dropped, and a child whose parent is gone or a tab whose tier is not known
moves too. What stays: the pins of the operator, and the tabs of a tier that has a row of its own.

A tab to move is marked (`moves_now`). A sleeping tab is not: it moves when it is woken. A tab another feature is working
on is marked and written by the mover once it is free.

Used by `routes/settings.py` and `settings/settings_view.py`.
"""
from __future__ import annotations

import logging
from collections.abc import Collection
from dataclasses import dataclass, field

from backend._common.state import SessionDef, save_sessions_meta, sessions_meta, sessions_overview
from backend.accounts.tier_account_settings import TierTable, read_table, row_of_tier
from backend.accounts.tier_accounts import (
    account_agent, home_account, home_for, is_asked_tab, is_bound_tab, runs_elsewhere, write_home)
from backend.terminal.tab_tier import tab_tier

logger = logging.getLogger(__name__)


@dataclass
class Switched:
    """What a switch did to the tabs of the agents."""

    moving: int = 0     # run elsewhere: moved at once, or when woken
    staying: int = 0    # run on the account already
    pinned: int = 0     # left alone: pinned
    by_row: int = 0     # left alone: their tier has a row of its own
    #: The tabs of `moving` to move at once, and the ones of `moving` that sleep and move when woken
    to_move: list[str] = field(default_factory=list)
    sleeping: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, int]:
        return {"moving": self.moving, "staying": self.staying, "pinned": self.pinned, "by_row": self.by_row,
                "asleep": len(self.sleeping)}


def _has_a_row(meta: SessionDef, table: TierTable) -> bool:
    """Whether a row of the table speaks for the tab, which the account of its agent then does not reach."""
    return not is_asked_tab(meta) and row_of_tier(table.rows, tab_tier(meta.id)) is not None


def count_bound_left(agent_id: str, account: str) -> int:
    """How many tabs bound to the agent (`account_with`) a switch of it to `account` would give that account: the ones
    that belong to another, but the pinned ones, those of a tier with a row of its own, and a child that `tabs new
    --account` named."""
    table = read_table()
    return sum(1 for meta in list(sessions_meta.values())
               if is_bound_tab(meta) and account_agent(meta) == agent_id and home_account(meta) != account
               and not meta.account_pinned and not meta.account_named and not _has_a_row(meta, table))


def switch_tabs(agent_ids: Collection[str], account: str) -> Switched:
    """Write that the tabs of the agents `agent_ids` belong to `account`, which the table already gives them."""
    table, switched = read_table(), Switched()
    tabs = [meta for meta in list(sessions_meta.values()) if account_agent(meta) in agent_ids]
    by_row = {meta.id for meta in tabs if _has_a_row(meta, table)}
    # Every choice is dropped before any tab is written, so that no child is written by its parent's old choice.
    for meta in tabs:
        if meta.id not in by_row:
            meta.child_account = None
            if not meta.account_pinned:
                meta.account_named = False
    for meta in tabs:
        if meta.account_pinned:
            switched.pinned += 1
        elif meta.id in by_row:
            switched.by_row += 1
        else:
            _switch_tab(meta, table, account, switched)
    save_sessions_meta()
    sessions_overview.notify()
    logger.info("agent switch: agents=%s account=%s moving=%d staying=%d pinned=%d by_row=%d asleep=%d",
                ",".join(sorted(agent_ids)), account, switched.moving, switched.staying, switched.pinned,
                switched.by_row, len(switched.sleeping))
    return switched


def _switch_tab(meta: SessionDef, table: TierTable, account: str, switched: Switched) -> None:
    """Write one tab that is neither pinned nor on a row, and count what that did."""
    written = write_home(meta, table)
    if written and meta.account_pinned:              # pinned while the others were written
        switched.pinned += 1
    elif written and not runs_elsewhere(meta, home_for(meta, table) or account):
        meta.moves_now = False                       # also takes back a switch the other way that has not moved it
        switched.staying += 1
    elif written and meta.sleep is not None:
        meta.moves_now = False
        switched.moving += 1
        switched.sleeping.append(meta.id)
    else:
        meta.moves_now = True
        switched.moving += 1
        switched.to_move.append(meta.id)
