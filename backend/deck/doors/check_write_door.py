"""What is refused when a `done_check` of the kind `peer_has_commit` is written, before the write is made: a machine the settings do not name
(`invalid_check:unknown_machine`), a repository the shared list does not name (`invalid_check:unknown_repo`) and a commit that is not on the branch the running copy
follows (`invalid_check:commit_not_on_branch`). Each would leave a check that never holds. Only the write that carries the field is judged, on the machine that keeps
the book. Used by `routes/deck.py` and `routes/deck_operator.py`.
"""
from __future__ import annotations

import asyncio
from typing import Any, Mapping

from backend._common import config as _config
from backend.deck.doors import commit_probe
from backend.deck.doors.refusal import raise_refused
from backend.deck.refused import Refused
from backend.deck.rules.done_check_rules import PEER_HAS_COMMIT, parse_check
from backend.remote_run.repo_list import listed_repos


async def check_written_check(values: Mapping[str, Any]) -> None:
    """Judge the `done_check` that `values` (the fields of a write) holds; nothing to judge without one. A line that is no check is left to the rules of the row."""
    line = values.get("done_check")
    if not isinstance(line, str):
        return
    check = parse_check(line)
    if isinstance(check, str) or check.kind != PEER_HAS_COMMIT:
        return
    if problems := await asyncio.to_thread(_problems, *check.arguments):
        raise_refused(Refused(problems))


def _problems(machine: str, repo: str, commit: str) -> list[str]:
    if machine not in _config.AGENT_MESSAGE_PEERS:
        return ["invalid_check:unknown_machine"]
    listed = listed_repos().get(repo)
    if listed is None:
        return ["invalid_check:unknown_repo"]
    return [] if commit_probe.on_followed_branch(listed, commit) else ["invalid_check:commit_not_on_branch"]
