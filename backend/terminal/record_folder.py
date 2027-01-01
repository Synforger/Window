"""Keeps the record of a conversation in the folder `claude --resume <id>` looks in first: the one named after the folder
the tab's agent works in. Once that folder is renamed, the records of its tabs are left under the old name, and a resume
may answer "No conversation found" although the record exists (Claude Code also looks in the other project folders, which
was seen not to find a record the client wrote).

Only folders of the same records (`projects`) as the tab's account are looked through: a conversation is never brought
from an account that keeps its own. All of it blocks (files): callers on the event loop run it in a thread.

Used by `session_resolver.py` before a tab is opened, by `fork/lineage.py` for where a conversation is read and written,
and by `lost_resume/lost_sensors.py`.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from backend._common import config
from backend._common.state import SessionDef

logger = logging.getLogger(__name__)

# Claude Code cuts a longer folder name here and ends it with a hash, which the client cannot make.
_MAX_FOLDER_NAME_CHARS = 200
# Set, it names the folder itself, whatever the working folder is.
_OWN_NAME_VARIABLE = "CLAUDE_CODE_PROJECT_DIR_NAME"


def folder_claude_looks_in(meta: SessionDef, account_id: str | None = None) -> Path | None:
    """The folder Claude Code looks in first for a conversation of the tab, run on `account_id` (its own account when
    None); None when it cannot be told."""
    agent = config.AGENTS.get(meta.agent_id) or {}
    cwd = agent.get("cwd")
    env = _environment_of(agent, account_id or meta.account_id)
    if not cwd or env.get(_OWN_NAME_VARIABLE):
        return None
    name = config.cwd_to_project_dirname(os.path.realpath(os.path.expanduser(cwd)))
    if len(name) > _MAX_FOLDER_NAME_CHARS:
        return None
    return Path(env.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser() / "projects" / name


def find_record(meta: SessionDef, claude_sid: str) -> Path | None:
    """The record of the conversation `claude_sid`: the one in the folder Claude Code looks in, else the newest one in
    another folder of the same records. None when there is none."""
    folder = folder_claude_looks_in(meta)
    if folder is None:
        return None
    in_place = folder / f"{claude_sid}.jsonl"
    if in_place.is_file():
        return in_place
    dated = [(modified_at, path) for path in folder.parent.glob(f"*/{claude_sid}.jsonl")
             if (modified_at := _modified_at(path)) is not None]
    return max(dated)[1] if dated else None


def folder_to_write_in(meta: SessionDef, source: Path) -> Path:
    """The folder a new conversation made from the record `source` goes in, when it stays in the same records: the one
    Claude Code looks in, or the source's own when that cannot be told or the source is kept somewhere else."""
    folder = folder_claude_looks_in(meta)
    if folder is None:
        return source.parent
    records = config.entity_key(folder.parent)
    is_same_records = records is not None and records == config.entity_key(source.parent.parent)
    return folder if is_same_records else source.parent


def bring_record(meta: SessionDef, claude_sid: str) -> None:
    """Give the record of the conversation `claude_sid` a place in the folder Claude Code looks in, when it is only in
    another one. It is a hard link, not a copy: Claude Code appends to a record, so the two names stay one conversation
    (`chain.segments` counts them once, and no older copy is left to be opened). A record that is there is never
    replaced."""
    folder, record = folder_claude_looks_in(meta), find_record(meta, claude_sid)
    if folder is None or record is None or record.parent == folder:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        os.link(record, folder / record.name)
    except FileExistsError:
        return          # another door that opens the tab brought it
    except OSError as error:
        logger.warning("record folder: the record could not be brought session=%s: %s", meta.id, error.strerror)
        return
    logger.info("record folder: brought the record to the folder claude looks in session=%s", meta.id)


def _environment_of(agent: dict, account_id: str | None) -> dict:
    """What the agent and the account add to the environment of a tab's claude; the account's goes first."""
    added = (agent.get("env"), (config.ACCOUNTS.get(account_id) or {}).get("env"))
    return {name: value for env in added if isinstance(env, dict) for name, value in env.items()}


def _modified_at(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None
