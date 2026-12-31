"""Once a day, asks Claude Code when each stored login ends, and hands what it printed to `expiry_alert.py`. See
`docs/reference/tab-stops.md`.

What the command prints names the account's mail address and organization, so none of it is logged or kept here: only
an exit code or the kind of failure.
"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

from backend._common import config
from backend._internal.check_process import run_check_process
from backend.rollover.rollover import TICK_SEC
from backend.tab_stop.alert_store import load_looked, save_looked
from backend.tab_stop.expiry_alert import tell_expiry
from backend.terminal.tab_environment import tab_environment

logger = logging.getLogger(__name__)

STATUS_ARGUMENTS = ("auth", "status", "--text")
# The command answered in about 1 s; the margin is for a loaded machine.
LOOK_TIMEOUT_SEC = 30
# The first hour of the day a look is made in: a warning days ahead is not worth a ring at night.
LOOK_FROM_HOUR = 9
_FOLDER_VARIABLE = "CLAUDE_CONFIG_DIR"


def _claim_accounts(today: str) -> list[str]:
    """The accounts not asked about yet today: each one, since each keeps its own stored sign-in. The day is marked
    before anything is run (write-ahead), so that a restart, or a command that fails, does not run it again the same
    day."""
    looked = load_looked()
    claimed: list[str] = []
    for account, settings in config.ACCOUNTS.items():
        folder = ((settings or {}).get("env") or {}).get(_FOLDER_VARIABLE)
        # A folder that is not there holds no login, and the command would make it.
        if looked.get(account) == today or folder and not Path(folder).expanduser().is_dir():
            continue
        looked[account] = today
        claimed.append(account)
    if claimed:
        save_looked(looked)
    return claimed


def _environment_of(account: str) -> dict[str, str]:
    """What the command is started with: a tab's environment (no API key) with the account's own folder."""
    own = dict((config.ACCOUNTS.get(account) or {}).get("env") or {})
    if own.get(_FOLDER_VARIABLE):
        own[_FOLDER_VARIABLE] = str(Path(own[_FOLDER_VARIABLE]).expanduser())
    inherited = {name: value for name, value in os.environ.items() if name != _FOLDER_VARIABLE}
    return tab_environment({**inherited, **own})


async def status_output(account: str, arguments: tuple[str, ...]) -> tuple[str, str]:
    """What `claude <arguments>` printed for the account's folder, and the kind of failure ("" for none). What it printed
    names the account's mail address and organization."""
    claude = config.CLAUDE_PATH
    if not claude:
        return "", "no claude_path"
    try:
        done = await run_check_process([str(Path(claude).expanduser()), *arguments], LOOK_TIMEOUT_SEC,
                                       env=_environment_of(account))
    except subprocess.TimeoutExpired:
        return "", "timed out"
    except OSError as error:
        return "", type(error).__name__
    return done.stdout, "" if done.returncode == 0 else f"exit {done.returncode}"


async def _status_text(account: str) -> str | None:
    """What the command printed about the account's login; None when it could not say."""
    output, failure = await status_output(account, STATUS_ARGUMENTS)
    if not failure:
        return output
    logger.warning("tab stop: the end of the login was not read account=%s reason=%s", account, failure)
    return None


async def tick(now: float | None = None) -> list[str]:
    """Ask about the accounts not asked about today. → the accounts the operator was warned about."""
    now = time.time() if now is None else now
    local = datetime.fromtimestamp(now)
    if local.hour < LOOK_FROM_HOUR:
        return []
    outputs: dict[str, str] = {}
    for account in await asyncio.to_thread(_claim_accounts, local.date().isoformat()):
        text = await _status_text(account)
        if text is not None:
            outputs[account] = text
    return await tell_expiry(outputs, now) if outputs else []


async def expiry_loop(interval_sec: float = TICK_SEC) -> None:
    """See every `interval_sec` whether an account is still to be asked about today."""
    logger.info("login expiry loop started (interval=%ds)", interval_sec)
    try:
        while True:
            await asyncio.sleep(interval_sec)
            try:
                await tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("login expiry loop iteration failed")
    except asyncio.CancelledError:
        logger.info("login expiry loop cancelled")
        raise
