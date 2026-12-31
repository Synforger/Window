"""The mark of a child tab whose task has not reached its terminal (`SessionDef.task_owed`).

The door that opens a child sets it (`routes/child_sessions.py`), and it is taken off when the task goes in: with the
command that starts the child's claude or typed after it (`terminal/first_message.py`), or in a message of the parent,
which is how a task that could not be handed over is sent afterwards (`routes/agent_messages.py`). `tabs children`
shows the children that still hold it. It is stored with the tab, so it survives a restart of the backend.
"""
from __future__ import annotations

import re

from backend._common.state import save_sessions_meta, sessions_meta, sessions_overview

#: The line of the block a child tab's first message carries its tier in (= written by `tabs new`, read by the launcher)
CHILD_START = re.compile(r"^<child-start>$", re.M)


def settle(session_id: str) -> None:
    """The task of the child went into its terminal. Nothing for a tab that owes none."""
    meta = sessions_meta.get(session_id)
    if meta is None or not meta.child or not meta.task_owed:
        return
    meta.task_owed = False
    save_sessions_meta()
    sessions_overview.notify()


def settle_by_message(session_id: str, text: str, sender: str | None) -> None:
    """`text` went into the tab's terminal, from the tab `sender` (None for the client and the operator): it settles the
    mark when it is the task itself (it carries the `<child-start>` block) or a message of the parent."""
    meta = sessions_meta.get(session_id)
    if meta is not None and meta.child and (CHILD_START.search(text) or (sender is not None and sender == meta.parent_id)):
        settle(session_id)
