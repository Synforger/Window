"""The timer that looks at the books (`doors/check_door.py`), in the backend's own event loop (what one look does is given by `loops.py`, which holds the mouths): once soon after the start, then every ten minutes,
the tasks whose `done_check` holds are closed and the requests made for the operator open the day after their due are asked about. Only the books this machine holds are looked at, so a request made
on the other machine is looked at by that machine's backend. The first look of a day in Japan also brings the hours of the open tasks to the latest record. The same timer receives the other machines' tables of accounts, looks at the rows of the operator's run that can start and have not, and counts
what the rows at work have used, and looks for the words of a row's request in the conversation it came out of, and watches for a stall (what each of those does is
given by `loops.py` too). Started by `loops.start_loops()`.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

logger = logging.getLogger(__name__)

# How long after the start the first look is (the tabs of the backend are known by then), and how often it looks after.
CHECK_FIRST_LOOK_SEC = 60.0
CHECK_PATROL_INTERVAL_SEC = 600.0

# What one look does: close the requests whose check holds and ask about the late ones. → how many it closed or asked about.
LookInBooks = Callable[[], Awaitable[int]]


async def check_loop(look: LookInBooks, *, runs: LookInBooks | None = None, accounts: LookInBooks | None = None,
                     running: LookInBooks | None = None, requests: LookInBooks | None = None, slips: LookInBooks | None = None,
                     estimates: LookInBooks | None = None,
                     first_look_sec: float = CHECK_FIRST_LOOK_SEC,
                     interval_sec: float = CHECK_PATROL_INTERVAL_SEC) -> None:
    """Look after `first_look_sec`, then every `interval_sec` seconds: `accounts` first (what the others look at rests on
    it), then `estimates`, `look`, `runs`, `running`, `requests` and `slips`. A look that fails is logged and the others are tried."""
    logger.info("deck check loop started (first look in %ss, then every %ss)", first_look_sec, interval_sec)
    looks = ((accounts, "deck check loop: %d tables of accounts received", "deck check loop: the receipt of the accounts failed"),
             (estimates, "deck check loop: %d rows took the latest record", "deck check loop: the refresh of the estimates failed"),
             (look, "deck check loop: %d requests closed or asked about", "deck check loop iteration failed"),
             (runs, "deck check loop: %d run rows told or marked stuck", "deck check loop: the look at the run failed"),
             (running, "deck check loop: %d rows at work counted anew", "deck check loop: the count of the rows at work failed"),
             (requests, "deck check loop: %d rows looked at for the words of their request", "deck check loop: the look for the words of requests failed"),
             (slips, "deck check loop: %d notices of a stall", "deck check loop: the watch for a stall failed"))
    try:
        await asyncio.sleep(first_look_sec)
        while True:
            for one, told, failed in looks:
                try:
                    if one is not None and (done := await one()):
                        logger.info(told, done)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception(failed)
            await asyncio.sleep(interval_sec)
    except asyncio.CancelledError:
        logger.info("deck check loop cancelled")
        raise
