"""Moves every tab of one or more agents to an account, after the table of accounts by tier has been written with that
account for them (`tier_accounts.agents`). The choices made before it give way: the account a child was named
(`tabs new --account`) and the one a tab chose for its children are dropped, and a child whose parent is gone or a tab
whose tier is not known moves too. What stays: the pins of the operator, and the tabs of a tier that has a row of its
own. Nothing is moved here: the account each tab belongs to is written (`tier_accounts.write_home`), and the fallback's
patrol, a wake-up and a rollover move it as they always do.

Used by `routes/settings.py`.
"""
from __future__ import annotations

import logging
from collections.abc import Collection
from dataclasses import asdict, dataclass

from backend._common.state import save_sessions_meta, sessions_meta, sessions_overview
from backend.accounts.tier_account_settings import read_table, row_of_tier
from backend.accounts.tier_accounts import account_agent, runs_elsewhere, write_home
from backend.terminal.tab_tier import tab_tier

logger = logging.getLogger(__name__)


@dataclass
class Switched:
    """What a switch did to the tabs of the agents."""

    moving: int = 0    # run elsewhere: they move at their next break or wake-up
    staying: int = 0   # run on the account already
    pinned: int = 0    # left alone: pinned
    by_row: int = 0    # left alone: their tier has a row of its own
    busy: int = 0      # another feature is working on them: the fallback's patrol writes them at its next look

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


def switch_tabs(agent_ids: Collection[str], account: str) -> Switched:
    """Write that the tabs of the agents `agent_ids` belong to `account`, which the table already gives them."""
    table, switched = read_table(), Switched()
    tabs = [meta for meta in list(sessions_meta.values()) if account_agent(meta) in agent_ids]
    by_row = {meta.id for meta in tabs if row_of_tier(table.rows, tab_tier(meta.id)) is not None}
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
        elif not write_home(meta, table):
            switched.busy += 1
        elif meta.account_pinned:                  # pinned while the others were written
            switched.pinned += 1
        elif runs_elsewhere(meta, account):
            switched.moving += 1
        else:
            switched.staying += 1
    save_sessions_meta()
    sessions_overview.notify()
    logger.info("agent switch: agents=%s account=%s moving=%d staying=%d pinned=%d by_row=%d busy=%d",
                ",".join(sorted(agent_ids)), account, switched.moving, switched.staying, switched.pinned,
                switched.by_row, switched.busy)
    return switched
