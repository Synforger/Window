"""Asking another machine's backend whether the version it runs contains a commit (`peer_has_commit`): each question of a look is asked once, all at the same time
and with no book held, and the answers are given to the look as they are (`with_answers`). Only the name of a repository of the shared list and a commit go out.
The other side is `doors/commit_probe.py`, behind the door at `PEER_HAS_COMMIT_PATH`. Used by `doors/check_door.py` and `routes/deck_peer.py`.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Iterable, Mapping

from backend._common import config as _config
from backend.deck.rules.done_check_rules import PEER_HAS_COMMIT, DoneCheck, Verdict
from backend.deck.rules.peer_commit_rules import judge_answer
from backend.deck.service.check_service import Look
from backend.peers.peer_call import call_peer
from backend.remote_run.repo_list import known_repos

logger = logging.getLogger(__name__)

PEER_HAS_COMMIT_PATH = "/agent-messages/deck/has-commit"
#: A machine that sleeps must not hold the look up
PEER_COMMIT_TIMEOUT_SEC = 20.0


async def ask(checks: Iterable[DoneCheck]) -> dict[DoneCheck, Verdict]:
    """What each of `checks` (of the kind `peer_has_commit`) finds now."""
    asked = list(dict.fromkeys(checks))
    listed = known_repos() if asked else {}
    verdicts = await asyncio.gather(*(_ask_one(check, listed) for check in asked))
    return dict(zip(asked, verdicts))


def with_answers(look: Look, answers: Mapping[DoneCheck, Verdict]) -> Look:
    """`look` with the checks another machine answers taken from `answers` (one that was not asked is not met)."""
    def looking(check: DoneCheck) -> Verdict:
        if check.kind != PEER_HAS_COMMIT:
            return look(check)
        return answers.get(check) or Verdict(False, "この回は訊いていない")

    return looking


async def _ask_one(check: DoneCheck, listed: Mapping[str, object]) -> Verdict:
    machine, repo, commit = check.arguments
    peer = _config.AGENT_MESSAGE_PEERS.get(machine)
    if peer is None:
        return Verdict(False, f"{machine} は設定の相手に無い")
    if repo not in listed:
        return Verdict(False, f"{repo} は共有の一覧に無い")
    try:
        reply = await call_peer(machine, peer, PEER_HAS_COMMIT_PATH, {"repo": repo, "commit": commit}, timeout=PEER_COMMIT_TIMEOUT_SEC)
    except Exception:  # noqa: BLE001 (one question that fails must not end the look at the other rows)
        logger.warning("deck check: %s could not be asked", machine, exc_info=True)
        return Verdict(False, f"{machine} に訊けなかった")
    return judge_answer(check, reply.status, reply.body)
