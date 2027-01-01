"""Which accounts of the settings are logged in to one login (= one Claude account of one organization).

Two accounts whose logins have the same mark (`usage/login_marks.py`) are one login to the usage limits: a limit of one
is the limit of the other, and a fallback from one to the other gains nothing.

Used by `routes/capacity.py`, `routes/accounts.py` and `tab_stop/tab_login.py`, which read the marks through here.
"""
from __future__ import annotations

from backend.usage.login_marks import read_login_marks

__all__ = ["read_login_marks", "same_login_groups", "same_login_partners"]


def same_login_groups(marks: dict[str, str | None]) -> list[list[str]]:
    """The accounts that share a mark, as one list of account ids per login, in the order of the settings. A login held by
    one account makes no group."""
    members: dict[str, list[str]] = {}
    for name, mark in marks.items():
        if mark is not None:
            members.setdefault(mark, []).append(name)
    return [group for group in members.values() if len(group) > 1]


def same_login_partners(marks: dict[str, str | None]) -> dict[str, list[str]]:
    """Each account → the other accounts that are logged in to the same login (empty when none)."""
    partners: dict[str, list[str]] = {name: [] for name in marks}
    for group in same_login_groups(marks):
        for name in group:
            partners[name] = [other for other in group if other != name]
    return partners
