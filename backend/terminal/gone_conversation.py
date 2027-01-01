"""Starts a tab anew when the record of the conversation it was to reopen is gone: `claude --resume` of such a
conversation ends at once ("No conversation found"), and the next opening of the tab would try it again. The tab drops the
conversation it sleeps in and the one it was to resume (a fork's or a move's), and is marked for a new one
(`SessionDef.new_conversation`), so that no older conversation of it is reopened in its place.

Gone is what no folder of records holds: a record that exists anywhere, and one that cannot be told (a folder that cannot
be read, an account's `projects` link that leads nowhere), is kept.

Used where a tab is about to be opened: `session_resolver.py`, `terminal/routes.py`, `first_message.py` and
`routes/agent_messages.py`.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Collection
from pathlib import Path

from backend._common import config
from backend._common.new_conversation_mark import NewConversationMark
from backend._common.state import SessionDef, save_sessions_meta, sessions_meta, sessions_overview

logger = logging.getLogger(__name__)

#: The mark a dropped conversation came from, as the log names it
SLEEP = "sleep"
RESUME = "resume"


def _is_there(path: Path) -> bool | None:
    """Whether there is a file at `path`; None when that cannot be told."""
    try:
        path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return None
    return True


def _leads_nowhere(folder: Path) -> bool:
    """Whether the folder, or the one that holds it, is a link to something that is not there."""
    return any(path.is_symlink() and not path.exists() for path in (folder, folder.parent))


def is_record_gone(claude_sid: str, known: str | None, folders: Collection[Path]) -> bool:
    """Whether the record of the conversation `claude_sid` is certainly gone: it is not at `known` (the path the tab kept,
    if any) and in none of the project folders under `folders`, each of which could be read or is not there at all.
    Blocking (files)."""
    if known and _is_there(Path(known)) is not False:
        return False
    is_any_listed = False
    for base in folders:
        try:
            projects = list(base.iterdir())
        except FileNotFoundError:
            if _leads_nowhere(base):
                return False        # what it held cannot be told
            continue                # an account no claude has run on yet
        except OSError:
            return False
        is_any_listed = True
        if any(_is_there(project / f"{claude_sid}.jsonl") is not False for project in projects):
            return False
    return is_any_listed


def _record_folders(meta: SessionDef) -> list[Path]:
    """Every folder a record of the tab may be in: each account's, and the one the tab's agent points Claude at itself
    (`env.CLAUDE_CONFIG_DIR`)."""
    env = (config.AGENTS.get(meta.agent_id) or {}).get("env")
    own = env.get("CLAUDE_CONFIG_DIR") if isinstance(env, dict) else None
    return [*config.CLAUDE_PROJECTS_DIRS, *([Path(own).expanduser() / "projects"] if own else [])]


def _named(meta: SessionDef) -> tuple[str, str | None, str] | None:
    """The conversation the tab would reopen by name: its id, the path of its record when the tab kept one, and the mark
    it came from. None when the tab names none (what it last ran is looked for where its record is)."""
    mark, resume_id = getattr(meta, "sleep", None), getattr(meta, "resume_session_id", None)
    if mark is not None and (meta.sleeping_claude_sid() is not None or resume_id is None):
        return mark.claude_sid, mark.record, SLEEP
    if resume_id:
        return resume_id, None, RESUME
    return None


async def drop_gone_conversation(session_id: str) -> bool:
    """Have the tab start anew when the record of the conversation it names is gone. → whether it does from now on."""
    meta = sessions_meta.get(session_id)
    if meta is None or meta.new_conversation is not None or (named := _named(meta)) is None:
        return False
    claude_sid, known, mark = named
    if not await asyncio.to_thread(is_record_gone, claude_sid, known, _record_folders(meta)):
        return False
    if sessions_meta.get(session_id) is not meta or _named(meta) != named or meta.new_conversation is not None:
        return False                # closed, moved or heard from while the folders were read
    meta.sleep = None
    meta.resume_session_id = None
    meta.new_conversation = NewConversationMark()
    save_sessions_meta()
    sessions_overview.notify()
    logger.info("gone conversation: the record is gone, the tab starts a new one session=%s mark=%s", session_id, mark)
    return True
