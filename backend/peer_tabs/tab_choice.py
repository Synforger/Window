"""Which of another machine's tabs this screen lists, and what their rows look like here. Pure: no file, no network,
no state. Called by `peer_board.py`.
"""
from __future__ import annotations

from collections.abc import Collection, Sequence

from backend._common.tab_id import is_tab_id
from backend.terminal.tier import DEFAULT_TIER

def _is_claude_tab(row: object) -> bool:
    """Whether `row` of the other machine's tab list is a Claude tab with an id this screen can use."""
    return isinstance(row, dict) and isinstance(row.get("id"), str) and is_tab_id(row["id"]) and not row.get("kind")


def _is_candidate(row: object, agent: str) -> bool:
    """Whether `row` may stand for a tier: a Claude tab of `agent`, neither a child nor a fork."""
    return _is_claude_tab(row) and row.get("agent_id") == agent and not row.get("child") and not row.get("parent_id")


def _age(row: dict) -> float:
    created = row.get("created_at")
    return created if isinstance(created, (int, float)) else 0


def _tier_tabs(rows: Sequence[object], agent: str, tiers: Sequence[str]) -> list[dict]:
    """At most one tab for each tier of `tiers`, in that order.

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


def _below(rows: Sequence[object], heads: list[dict]) -> list[dict]:
    """Every child and fork under the tabs `heads`, and every one under those, in the order of the list."""
    listed = {row["id"] for row in heads}
    waiting = [row for row in rows
               if _is_claude_tab(row) and isinstance(row.get("parent_id"), str) and row["id"] not in listed]
    while found := {row["id"] for row in waiting if row["id"] not in listed and row["parent_id"] in listed}:
        listed |= found
    return [row for row in waiting if row["id"] in listed]


def choose_rows(rows: Sequence[object], agent: str, tiers: Sequence[str],
                made: Collection[str] = frozenset()) -> list[dict]:
    """The rows of the other machine's tab list to list here: the tab of each tier of `tiers` and the tabs of `made`
    (made from this screen), then every child and fork under those tabs. A child or fork of any other tab is not
    listed."""
    heads = _tier_tabs(rows, agent, tiers)
    chosen = {row["id"] for row in heads}
    heads += [row for row in rows if _is_claude_tab(row) and row["id"] in made and row["id"] not in chosen]
    return heads + _below(rows, heads)


def listed_row(row: dict, peer: str, as_agent: str, pin: dict) -> dict:
    """A chosen row as `GET /sessions?peers=1` lists it here. Its parent, title, tier and place in or above "Other"
    stay the other machine's; a folder of the list named under its agent is named under `as_agent`. `pin` is its `pin`
    and `pin_folder` in this machine's list: no pin of the other machine counts here."""
    out = {**row, "peer": peer, "agent_id": as_agent, "parent_id": row.get("parent_id") or None, **pin}
    folder, agent = row.get("list_folder"), row.get("agent_id")
    if isinstance(folder, str) and folder.startswith(f"{agent}/"):
        out["list_folder"] = as_agent + folder[len(str(agent)):]
    return out


def _overview_of_listed(row: dict) -> dict:
    """An overview row made from the list row alone, for a tab the other machine's stream has said nothing about yet."""
    keys = ("last_seen_at", "tier", "title", "account_id", "fallback_from", "account_pinned", "child_account",
            "parent_home", "account_on_wake", "list_in_other", "landed_at")
    return {**{key: row.get(key) for key in keys}, "busy": False, "waiting_input": False,
            "asleep": bool(row.get("sleep")), "wake": None}


def overview_row(row: dict, heard: dict | None, *, is_unreachable: bool) -> dict:
    """The overview row of a listed tab: what the other machine's stream last said (`heard`), else what its list row
    says. While the machine does not answer, the tab shows no work and waits for no input."""
    base = heard if heard is not None else _overview_of_listed(row)
    out = {**base, "pin": row["pin"], "pin_folder": row["pin_folder"], "peer": row["peer"], "unreachable": is_unreachable}
    if is_unreachable:
        out.update(busy=False, waiting_input=False)
    return out
