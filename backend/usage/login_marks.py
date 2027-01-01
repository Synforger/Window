"""The mark of a login (= one Claude account of one organization) and the mark each account of the settings is logged in
with. The mark is 12 hex digits of a hash of the account uuid and the organization uuid: no uuid, mail address or name of
the login is returned, logged or kept.

Each account keeps its login in the `oauthAccount` of its own `.claude.json`: the one in the account's
`env.CLAUDE_CONFIG_DIR` folder, or `~/.claude.json` for an account without one (the same rule as the account's `projects`
folder in `_common/config.py`). Reads those files. Used by `answer_accounts.py`, `record_logins.py`,
`accounts/login_identity.py` and `accounts/switch_readiness.py`.
"""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MARK_LENGTH = 12
#: a config file already read → (modified time, size, its mark): the file is read again only when it changed
_marks_by_file: dict[Path, tuple[int, int, str | None]] = {}


def login_mark(account_uuid: str, organization_uuid: str) -> str:
    """The mark of the login of these two uuids."""
    return hashlib.sha256(f"{account_uuid}|{organization_uuid}".encode()).hexdigest()[:MARK_LENGTH]


def read_login_marks(accounts: dict[str, Any]) -> dict[str, str | None]:
    """Each account of the settings → the mark of its login, or None when its login cannot be read (no file, not JSON, no
    `oauthAccount` with both uuids). An account with no mark is compared with none."""
    return {name: _mark_of_file(config_file_of(cfg)) for name, cfg in accounts.items()}


def config_file_of(account_config: dict[str, Any] | None) -> Path:
    """The `.claude.json` Claude Code keeps for an account: its login, and the folders trusted under it."""
    env = (account_config or {}).get("env") or {}
    folder = env.get("CLAUDE_CONFIG_DIR")
    return Path(folder).expanduser() / ".claude.json" if folder else Path.home() / ".claude.json"


def _mark_of_file(path: Path) -> str | None:
    try:
        status = path.stat()
    except OSError:
        _marks_by_file.pop(path, None)
        return None
    cached = _marks_by_file.get(path)
    if cached is not None and cached[:2] == (status.st_mtime_ns, status.st_size):
        return cached[2]
    mark = _read_mark(path)
    _marks_by_file[path] = (status.st_mtime_ns, status.st_size, mark)
    return mark


def _read_mark(path: Path) -> str | None:
    try:
        login = json.loads(path.read_text(encoding="utf-8")).get("oauthAccount")
    except (OSError, ValueError, AttributeError):
        logger.debug("login_marks: the login in %s could not be read", path)
        return None
    if not isinstance(login, dict):
        return None
    account_uuid, organization_uuid = login.get("accountUuid"), login.get("organizationUuid")
    if not (isinstance(account_uuid, str) and account_uuid and isinstance(organization_uuid, str) and organization_uuid):
        return None
    return login_mark(account_uuid, organization_uuid)
