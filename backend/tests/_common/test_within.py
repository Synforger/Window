"""A wait with a limit ends when it is cancelled, also when what it waited for comes at the same moment, and the backend
waits in no other way."""
import asyncio
import re
from pathlib import Path

import pytest

from backend._common.within import within
from backend.tests.async_run import run

BACKEND = Path(__file__).resolve().parents[2]


def test_the_result_comes_back_and_a_wait_past_its_limit_raises():
    async def answer() -> int:
        return 7

    async def scenario() -> None:
        assert await within(answer(), 5) == 7
        never = asyncio.get_running_loop().create_future()
        with pytest.raises(TimeoutError):
            await within(never, 0.01)
        assert never.cancelled()

    run(scenario())


def test_a_loop_that_waits_ends_when_it_is_cancelled_as_an_item_comes():
    async def scenario() -> bool:
        items: asyncio.Queue = asyncio.Queue()

        async def read_for_good() -> None:
            while True:
                await within(items.get(), 25)

        reader = asyncio.create_task(read_for_good())
        await asyncio.sleep(0)
        items.put_nowait("a frame")
        await asyncio.sleep(0)
        reader.cancel()
        ended, _ = await asyncio.wait({reader}, timeout=1)
        return bool(ended)

    assert run(scenario())


def test_no_module_of_the_backend_calls_wait_for():
    callers = [str(path.relative_to(BACKEND)) for path in sorted(BACKEND.rglob("*.py"))
               if "tests" not in path.relative_to(BACKEND).parts
               and re.search(r"\basyncio\.wait_for\(|from asyncio import .*\bwait_for\b", path.read_text(encoding="utf-8"))]
    assert callers == []
