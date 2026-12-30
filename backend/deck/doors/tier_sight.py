"""Which tiers a tab may be shown by name in the answers of Deck.

A tab is shown its own tier and those above it, and any other tier whose folder is on this machine when the guard says the tab may read that
folder (`deck_covers_check`, the question that decides which books it reads). A tier whose folder is not on this machine cannot be judged
here: the guard of this machine declares only the boundaries of this machine, and takes a folder of the other one for a folder outside every
boundary. So it is hidden, unless the machine that keeps the book vouched for it: that machine names, beside its answer to a carried call,
the tiers of its own that lie in no boundary (`tiers_outside_boundaries`). The rows keep the ids as they are; only what is answered changes.
Used by `relay/relay_route.py` and `relay/relay_take.py`.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Collection, Iterable

from backend.deck.doors.assignee_book import NO_SESSION
from backend.deck.doors.caller import Caller
from backend.deck.doors.guard_commands import covers_command
from backend.deck.doors.tier_folders import agent_folder_of
from backend.deck.doors.tier_id import split_tier_id, tiers_above
from backend.terminal.tier import tier_path
from backend.tickets import guard_command
from backend.tickets.ticket_checks import session_of

#: How long an answer of the guard is used (a tab that reads into a boundary meanwhile is shown its tiers this much later).
ANSWER_TTL_SEC = 60.0
#: How many questions to the guard run at the same time.
ASKS_MAX = 4

#: What the guard answered: (session, the reader's folder, the folder asked about) -> (until when it is used, may be shown).
_answers: dict[tuple[str, str, str], tuple[float, bool]] = {}


async def hidden_tiers(tier_ids: Iterable[str], reader: Caller, vouched: Collection[str]) -> set[str]:
    """Those of `tier_ids` the tab `reader` may not be shown; `vouched` are those the machine of the book says lie in no boundary."""
    known = {reader.tier_id, *tiers_above(reader.tier_id), *vouched}
    asked = [tier_id for tier_id in tier_ids if tier_id not in known]
    if not asked:
        return set()
    shown = await _readable(asked, await asyncio.to_thread(session_of, reader.tab_id), str(reader.working_folder))
    return set(asked) - shown


async def tiers_outside_boundaries(tier_ids: Iterable[str]) -> set[str]:
    """Those of `tier_ids` whose folder is on this machine and that a reader who has read nothing and works nowhere may read."""
    return await _readable(list(tier_ids), NO_SESSION, "")


async def _readable(tier_ids: list[str], session: str, working_folder: str) -> set[str]:
    """Those of `tier_ids` whose folder is here and may be read by `session` working in `working_folder` (empty: nowhere)."""
    folders = await asyncio.to_thread(lambda: {tier_id: _folder_here(tier_id) for tier_id in tier_ids})
    here = {tier_id: folder for tier_id, folder in folders.items() if folder is not None}
    turns = asyncio.Semaphore(ASKS_MAX)

    async def ask(folder: Path) -> bool:
        async with turns:
            return await _may_read(session, working_folder, str(folder))

    answers = await asyncio.gather(*(ask(folder) for folder in here.values()))
    return {tier_id for tier_id, may in zip(here, answers) if may}


async def _may_read(session: str, working_folder: str, place: str) -> bool:
    """What the guard answers, asked again after `ANSWER_TTL_SEC`. A machine with no guard has no boundary; a guard that cannot answer says no."""
    command = covers_command()
    if command is None:
        return True
    key = (session, working_folder, place)
    now = time.monotonic()
    kept = _answers.get(key)
    if kept is not None and now < kept[0]:
        return kept[1]
    may = (await guard_command.run_command(command, {"session": session, "place": place, "folder": working_folder})).status == 0
    for old in [name for name, (until, _) in _answers.items() if until <= now]:
        del _answers[old]
    _answers[key] = (now + ANSWER_TTL_SEC, may)
    return may


def _folder_here(tier_id: str) -> Path | None:
    """The folder of the tier when it is on this machine."""
    parts = split_tier_id(tier_id)
    agent_folder = agent_folder_of(parts[0]) if parts is not None else None
    if parts is None or agent_folder is None:
        return None
    folder = tier_path(agent_folder, parts[1])
    return folder if folder.is_dir() else None


def forget_all() -> None:
    """Forget every answer (between tests)."""
    _answers.clear()
