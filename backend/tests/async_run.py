"""Runs a coroutine to its end on a loop of its own, for the tests that have no async runner. The loop is closed and
never made the thread's current loop, so a test run first or last leaves the loops other tests look for as they were."""
from __future__ import annotations

import asyncio
from typing import Any, Coroutine


def run(coroutine: Coroutine[Any, Any, Any]) -> Any:
    """The result of `coroutine`, run to its end. The tasks it left are stopped and ended before the loop is closed, as
    `asyncio.run` does: one left half stopped is reported as an error in whatever test runs when it is collected."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coroutine)
    finally:
        loop.run_until_complete(_stop_the_rest())
        loop.close()


async def _stop_the_rest() -> None:
    left = asyncio.all_tasks() - {asyncio.current_task()}
    for task in left:
        task.cancel()
    await asyncio.gather(*left, return_exceptions=True)


def run_and_settle(coroutine: Coroutine[Any, Any, Any]) -> Any:
    """The result of `coroutine`, run to its end together with the tasks it started and did not wait for."""
    async def settle() -> Any:
        result = await coroutine
        others = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
        await asyncio.gather(*others)
        return result
    return run(settle())
