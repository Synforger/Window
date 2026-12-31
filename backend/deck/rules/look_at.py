"""What the operator opens to see what a row is about (`look_at`): each entry is `<title>: <path or URL>`, the title in words the operator reads and the target a path
from the home folder (`~/...`), a path from the root or a web address. Pure. Used by `service/item_service.py` and `cli/deck_look_at.py`; the screen reads the same form
(`frontend/src/features/deck/lookAt.js`).
"""
from __future__ import annotations

import re
from typing import Iterable

_ENTRY = re.compile(r"^(?P<title>\S.*?)\s*[:：]\s*(?P<target>(?:~/|/|https?://)\S.*)$")


def split_entry(entry: str) -> tuple[str, str] | None:
    """The title and the target of an entry; None for one that is not in the form."""
    found = _ENTRY.match(entry.strip())
    return (found["title"], found["target"].strip()) if found else None


def look_at_problems(entries: Iterable[str]) -> list[str]:
    """`look_at_form:<entry>` for each entry that is not `<title>: <path or URL>`."""
    return [f"look_at_form:{entry}" for entry in entries if split_entry(entry) is None]
