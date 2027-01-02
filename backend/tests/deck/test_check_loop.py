"""The timer of the look at the requests made for the operator: it looks once after the first wait and then every interval, a look that fails does not stop it, and it stops when cancelled."""
from __future__ import annotations

import asyncio

import pytest

from backend.deck import check_loop


def test_it_looks_after_the_first_wait_then_every_interval_and_goes_on_after_a_look_that_failed() -> None:
    looks: list[int] = []

    async def look() -> int:
        looks.append(len(looks))
        if len(looks) == 2:
            raise RuntimeError("one look failed")
        return 1

    async def run() -> None:
        task = asyncio.create_task(check_loop.check_loop(look, first_look_sec=0.01, interval_sec=0.01))
        while len(looks) < 4:
            await asyncio.sleep(0.005)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(asyncio.wait_for(run(), 5))
    assert len(looks) >= 4


def test_each_pass_also_looks_at_the_run_even_after_a_look_that_failed() -> None:
    runs: list[int] = []

    async def look() -> int:
        raise RuntimeError("the look at the requests failed")

    async def look_at_the_run() -> int:
        runs.append(len(runs))
        return 0

    async def run() -> None:
        task = asyncio.create_task(check_loop.check_loop(look, runs=look_at_the_run, first_look_sec=0.01, interval_sec=0.01))
        while len(runs) < 2:
            await asyncio.sleep(0.005)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(asyncio.wait_for(run(), 5))


def test_the_interval_is_ten_minutes() -> None:
    assert check_loop.CHECK_PATROL_INTERVAL_SEC == 600.0


def test_each_pass_also_brings_the_estimates_up_to_the_record_after_the_other_machines_tables() -> None:
    order: list[str] = []

    async def look() -> int:
        order.append("requests")
        return 0

    async def accounts() -> int:
        order.append("accounts")
        return 0

    async def estimates() -> int:
        order.append("estimates")
        return 1

    async def run() -> None:
        task = asyncio.create_task(check_loop.check_loop(look, accounts=accounts, estimates=estimates, first_look_sec=0.01, interval_sec=0.01))
        while len(order) < 3:
            await asyncio.sleep(0.005)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(asyncio.wait_for(run(), 5))
    assert order[:3] == ["accounts", "estimates", "requests"]
