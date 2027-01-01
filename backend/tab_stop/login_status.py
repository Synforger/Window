"""Reads whether a config folder is signed in, and until when, from `claude auth status`. See
`docs/reference/error-resume.md`.

One folder is asked about at most once in `READ_EVERY_SEC`, whatever it answered. The answer names the account's mail
address and organization, so only the two values read here leave this file: nothing printed is logged or kept.

Used by the login resume (`backend/error_resume/login_sensors.py` and `login_patrol.py`) and by
`backend/accounts/switch_readiness.py`.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path

from backend._common import config
from backend.error_resume.login_judgement import FolderLogin
from backend.tab_stop.expiry_patrol import status_output

logger = logging.getLogger(__name__)

# Without `--text` the command prints JSON.
STATUS_ARGUMENTS = ("auth", "status")
# How long an answer, or the lack of one, stands.
READ_EVERY_SEC = 5 * 60
_FOLDER_VARIABLE = "CLAUDE_CONFIG_DIR"

# Memory only: after a restart of the backend each folder is asked about once more.
_reads: dict[str, tuple[float, FolderLogin | None]] = {}
# The day each folder was last found to answer without the end of its login.
_missing_logged: dict[str, date] = {}


def folder_of(account: str) -> str:
    """The config folder the account signs in from, "" for Claude Code's own default."""
    folder = ((config.ACCOUNTS.get(account) or {}).get("env") or {}).get(_FOLDER_VARIABLE)
    return str(Path(folder).expanduser()) if folder else ""


def _parse(output: str) -> FolderLogin | None:
    """The answer in `output`; None when it is not one."""
    try:
        said = json.loads(output)
    except ValueError:
        return None
    if not isinstance(said, dict) or not isinstance(said.get("loggedIn"), bool):
        return None
    try:
        end = datetime.fromisoformat(str(said.get("loginExpiresAt")).replace("Z", "+00:00"))
    except ValueError:
        return FolderLogin(said["loggedIn"])
    return FolderLogin(said["loggedIn"], end.timestamp() if end.tzinfo is not None else None)


async def login_of(account: str, now: float, *, max_age_sec: float = READ_EVERY_SEC) -> FolderLogin | None:
    """What the folder of `account` says about its login; None when it cannot say. An answer read within `max_age_sec`
    stands (0 = ask now)."""
    folder = folder_of(account)
    read = _reads.get(folder)
    if read is not None and now - read[0] < max_age_sec:
        return read[1]
    # A folder that is not there holds no login, and the command would make it.
    if folder and not Path(folder).is_dir():
        return None
    _reads[folder] = (now, None)            # before the wait: a second caller does not run the command again
    output, failure = await status_output(account, STATUS_ARGUMENTS)
    login = _parse(output)
    # A folder that is signed out answers so with a failing exit code. A failed command that says it is signed in is not
    # taken at its word.
    if failure and login is not None and login.logged_in:
        login = None
    _reads[folder] = (now, login)
    if login is None:
        logger.warning("login resume: the login was not read account=%s reason=%s", account,
                       failure or "not an answer")
    elif login.logged_in and login.expires_at is None:
        today = datetime.fromtimestamp(now).date()
        if _missing_logged.get(folder) != today:
            _missing_logged[folder] = today
            logger.warning("login resume: the login status has no loginExpiresAt account=%s", account)
    return login
