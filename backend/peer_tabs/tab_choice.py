"""Which of another machine's tabs this screen lists, and what their rows look like here. Pure: no file, no network,
no state. Called by `peer_board.py`.
"""
from __future__ import annotations

from collections.abc import Sequence

from backend._common.tab_id import is_tab_id
from backend.terminal.tier import DEFAULT_TIER

#: What a listed row says about this machine's list: no pin of the other machine counts here, and it is never "Other".
_NOT_PLACED = {"pin": None, "pin_folder": None, "list_in_other": False}


def _is_candidate(row: object, agent: str) -> bool:
    """Whether `row` of the other machine's tab list may be listed at all: a Claude tab of `agent`, neither a child nor
    a fork."""
    return (isinstance(row, dict) and isinstance(row.get("id"), str) and is_tab_id(row["id"])
            and row.get("agent_id") == agent and not row.get("child") and not row.get("parent_id")
            and not row.get("kind"))


def _age(row: dict) -> float:
    created = row.get("created_at")
    return created if isinstance(created, (int, float)) else 0


def choose_rows(rows: Sequence[object], agent: str, tiers: Sequence[str]) -> list[dict]:
    """The rows of the other machine's tab list to list here: at most one for each tier of `tiers`, in that order.

    A tier's tab is the one marked for it (`tier_tab`). The `normal` tier may have no marked tab; then it is the oldest
    unmarked tab that works in `normal`.
    """
    candidates = [row for row in rows if _is_candidate(row, agent)]
    chosen: list[dict] = []
    for tier in dict.fromkeys(tiers):
        found = [row for row in candidates if row.get("tier_tab") == tier]
        if not found and tier == DEFAULT_TIER:
            found = [row for row in candidates if not row.get("tier_tab") and row.get("tier") == DEFAULT_TIER]
        if found:
            chosen.append(min(found, key=_age))
    return chosen


def listed_row(row: dict, peer: str, as_agent: str) -> dict:
    """A chosen row as `GET /sessions?peers=1` lists it here."""
    return {**row, "peer": peer, "agent_id": as_agent, "parent_id": None, **_NOT_PLACED}


def _overview_of_listed(row: dict) -> dict:
    """An overview row made from the list row alone, for a tab the other machine's stream has said nothing about yet."""
    keys = ("last_seen_at", "tier", "title", "account_id", "fallback_from", "account_pinned", "child_account",
            "parent_home", "account_on_wake", "landed_at")
    return {**{key: row.get(key) for key in keys}, "busy": False, "waiting_input": False,
            "asleep": bool(row.get("sleep")), "wake": None}


def overview_row(row: dict, heard: dict | None, *, is_unreachable: bool) -> dict:
    """The overview row of a listed tab: what the other machine's stream last said (`heard`), else what its list row
    says. While the machine does not answer, the tab shows no work and waits for no input."""
    base = heard if heard is not None else _overview_of_listed(row)
    out = {**base, **_NOT_PLACED, "peer": row["peer"], "unreachable": is_unreachable}
    if is_unreachable:
        out.update(busy=False, waiting_input=False)
    return out
