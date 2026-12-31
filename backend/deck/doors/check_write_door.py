"""What is refused when a `done_check` of the kind `peer_has_commit` is written, before the write is made: a machine the settings do not name
(`invalid_check:unknown_machine`), a repository this machine does not list (`invalid_check:unknown_repo`), a commit that is not on the branch the running copy
follows (`invalid_check:commit_not_on_branch`), and for a repository of the machine's own list, one the other machine does not list either (`unknown_repo`) or
cannot say it lists (`invalid_check:peer_not_answering`). Each would leave a check that never holds. Only the write that carries the field is judged.

A write of a book the other machine keeps is judged there, after its body has arrived, so what the body names is looked at here before it is carried
(`check_carried_checks`): a name goes there as it is only when the shared list holds it or the other machine has said it lists it.
Used by `routes/deck.py`, `routes/deck_operator.py` and `deck/relay/relay_route.py`.
"""
from __future__ import annotations

import asyncio
from typing import Any, Mapping

from backend._common import config as _config
from backend.deck.doors import commit_probe, peer_commit
from backend.deck.doors.refusal import raise_refused
from backend.deck.refused import Refused
from backend.deck.rules.done_check_rules import PEER_HAS_COMMIT, check_values_in, parse_check
from backend.remote_run.machine_repo_list import checkable_repos
from backend.remote_run.repo_list import known_repos


async def check_written_check(values: Mapping[str, Any]) -> None:
    """Judge the `done_check` that `values` (the fields of a write) holds; nothing to judge without one. A line that is no check is left to the rules of the row."""
    line = values.get("done_check")
    if not isinstance(line, str):
        return
    check = parse_check(line)
    if isinstance(check, str) or check.kind != PEER_HAS_COMMIT:
        return
    machine, repo, commit = check.arguments
    if problems := await asyncio.to_thread(_problems, machine, repo, commit):
        raise_refused(Refused(problems))
    if repo not in await asyncio.to_thread(known_repos):
        await _require_listed_on(machine, repo, commit)


async def check_carried_checks(keeper: str, body: object) -> None:
    """Judge the lines of checks in the body of a write before it is carried to `keeper`, the machine that keeps its book. A line that cannot be read is refused
    here (the keeper would refuse it, with the name already there), and so is a `peer_has_commit` about a repository this machine does not list (to ask the
    keeper about it would let anyone try what it lists). One this machine's own list alone holds is carried once the keeper says it lists it. Any other check,
    and a repository of the shared list, go as they are."""
    for line in check_values_in(body):
        check = parse_check(line) if isinstance(line, str) else "unreadable"
        if isinstance(check, str):
            raise_refused(Refused([f"invalid_check:{check}"]))
        if check.kind != PEER_HAS_COMMIT:
            continue
        _, repo, commit = check.arguments
        if repo in await asyncio.to_thread(known_repos):
            continue
        if repo not in await asyncio.to_thread(checkable_repos):
            raise_refused(Refused(["invalid_check:unknown_repo"]))
        await _require_listed_on(keeper, repo, commit)


def _problems(machine: str, repo: str, commit: str) -> list[str]:
    if machine not in _config.AGENT_MESSAGE_PEERS:
        return ["invalid_check:unknown_machine"]
    listed = checkable_repos().get(repo)
    if listed is None:
        return ["invalid_check:unknown_repo"]
    return [] if commit_probe.on_followed_branch(listed, commit) else ["invalid_check:commit_not_on_branch"]


async def _require_listed_on(machine: str, repo: str, commit: str) -> None:
    """Ask `machine` once, by a hash, whether it lists `repo`; refused unless it says it does."""
    peer = _config.AGENT_MESSAGE_PEERS.get(machine)
    listed = None if peer is None else await peer_commit.peer_lists(machine, peer, repo, commit)
    if listed is None:
        raise_refused(Refused(["invalid_check:peer_not_answering"]))
    if not listed:
        raise_refused(Refused(["invalid_check:unknown_repo"]))
