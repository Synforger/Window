"""Whether a claude started in an agent's folder on an account would stop before it does anything: at the window that
asks to trust the folder, or signed out. Asked before the tabs of an agent are switched to the account. Reads only; it
writes no trust.

Claude Code asks for trust in a folder unless the folder, or one above it, is recorded as trusted in the account's
`.claude.json` (`projects.<path>.hasTrustDialogAccepted`). The sign-in is asked of `claude auth status`. What cannot be
read is "not known": it refuses nothing and is reported.

Used by `routes/settings.py`.
"""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

from backend._common import config
from backend._common.agent_roles import account_bindings
from backend.tab_stop.login_status import login_of
from backend.usage.login_marks import config_file_of

#: What stands in the way, or is not known
TRUST = "trust"
LOGIN = "login"


@dataclass(frozen=True)
class Readiness:
    """`refused` is what is known to stop the tabs (`TRUST`, `LOGIN`), None when nothing is; `unchecked` lists what could
    not be told. `untrusted` is the agents whose folder is not trusted, when that is what refuses."""

    refused: str | None = None
    unchecked: tuple[str, ...] = ()
    untrusted: tuple[str, ...] = ()


def agent_folders(agent_ids: Collection[str]) -> dict[Path, str]:
    """The folders the tabs that move with the agents start in: each agent's and those bound to it (`account_with`), and
    the folder of the agent of the child tabs of each of them. → folder → the first of those agents that starts there."""
    bound = account_bindings(config.AGENTS)[0]
    switched = [*agent_ids, *(name for name, owner in bound.items() if owner in agent_ids)]
    names = [name for agent_id in switched
             for name in (agent_id, (config.AGENTS.get(agent_id) or {}).get("child_agent")) if name]
    folders: dict[Path, str] = {}
    for name in names:
        if folder := (config.AGENTS.get(name) or {}).get("cwd"):
            folders.setdefault(Path(folder).expanduser(), name)
    return folders


def untrusted_folders(account: str, folders: Collection[Path]) -> list[Path] | None:
    """The folders that are not trusted under the account; None when the account's file cannot be read."""
    try:
        recorded = json.loads(config_file_of(config.ACCOUNTS.get(account)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(recorded, dict):
        return None
    projects = recorded.get("projects")
    projects = projects if isinstance(projects, dict) else {}
    trusted = {path for path, entry in projects.items()
               if isinstance(entry, dict) and entry.get("hasTrustDialogAccepted") is True}
    return [folder for folder in folders
            if not any(str(path) in trusted for spelled in (folder, folder.resolve())
                       for path in (spelled, *spelled.parents))]


async def read_readiness(account: str, folders: Mapping[Path, str]) -> Readiness:
    """What is known to stop the tabs that start in `folders` (folder → the agent that starts there) on the account, and
    what cannot be told."""
    now = time.time()
    untrusted = await asyncio.to_thread(untrusted_folders, account, folders)
    if untrusted:
        return Readiness(refused=TRUST, untrusted=tuple(folders[folder] for folder in untrusted))
    login = await login_of(account, now, max_age_sec=0)
    if login is not None and (not login.logged_in or (login.expires_at is not None and login.expires_at <= now)):
        return Readiness(refused=LOGIN)
    unchecked = [name for name, known in ((TRUST, untrusted is not None), (LOGIN, login is not None)) if not known]
    return Readiness(unchecked=tuple(unchecked))
