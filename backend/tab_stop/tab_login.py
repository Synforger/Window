"""Reads which login each account and tab is on, and the name an account is shown by. Blocking (files).

Used by `alert_patrol.py`, `expiry_alert.py` and `stop_reason.py`.
"""
from __future__ import annotations

from backend._common import config
from backend._common.state import SessionDef
from backend.accounts import login_identity


def account_of_tab(meta: SessionDef) -> str:
    """The account the tab runs on now."""
    return meta.account_id or config.default_account_id() or ""


def read_logins() -> dict[str, str]:
    """Each account of the settings → a name of its login, the same for accounts logged in to one login. An account whose
    login cannot be read stands for a login of its own."""
    return {account: mark or account for account, mark in login_identity.read_login_marks(config.ACCOUNTS).items()}


def account_name(account: str) -> str:
    """The name the settings show the account by."""
    return str((config.ACCOUNTS.get(account) or {}).get("display_name") or account)
