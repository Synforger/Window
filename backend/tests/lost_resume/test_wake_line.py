"""The line of tabs waiting to be started (`lost_resume/wake_line.py`): what a start that failed or raised leaves, and
that nothing is started once the line is cancelled."""
from __future__ import annotations

import asyncio

from backend.lost_resume.lost_judgement import WAKE_SLOTS, Waking
from backend.lost_resume.wake_line import WakeLine
from backend.tests.async_run import run


async def _to_the_end() -> None:
    while others := asyncio.all_tasks() - {asyncio.current_task()}:
        await asyncio.wait(others)


def _line() -> WakeLine:
    return WakeLine(short_of_memory=lambda: False)


def _starts(started: list[str], answers: dict[str, bool]):
    async def _one(session_id: str) -> bool:
        started.append(session_id)
        return answers.get(session_id, True)
    return _one


def test_a_child_waits_when_its_parent_failed_to_start_while_the_look_was_reading():
    started: list[str] = []

    async def _once():
        line = _line()
        start_of = _starts(started, {"parent": False})
        line.start("parent", start_of("parent"))
        line.stop_filling()                     # a look begins and leaves the parent, which is under way, unread
        await _to_the_end()                     # the start fails before the look is over
        line.offer((Waking("child", "parent", 1.0),), set(), start_of)
        await _to_the_end()
    run(_once())
    assert started == ["parent"]


def test_a_start_that_raises_frees_its_slot_and_the_tab_goes_behind():
    started: list[str] = []

    async def _once():
        line = _line()

        async def _one(session_id: str) -> bool:
            started.append(session_id)
            if session_id == "t4":
                raise RuntimeError("no terminal")
            return True
        tabs = tuple(Waking(f"t{n}", None, float(n)) for n in range(WAKE_SLOTS + 1))
        line.offer(tabs, set(), _one)
        await _to_the_end()
        first = list(started)
        started.clear()
        line.stop_filling()
        line.offer(tabs, set(), _one)
        await _to_the_end()
        return first, list(started)
    first, second = run(_once())
    assert first == ["t4", "t3", "t2", "t1", "t0"]
    assert second[-1] == "t4"


def test_nothing_more_is_started_once_the_line_is_cancelled():
    started: list[str] = []

    async def _once():
        line = _line()

        async def _one(session_id: str) -> bool:
            started.append(session_id)
            await asyncio.sleep(60)
            return True
        line.offer(tuple(Waking(f"t{n}", None, float(n)) for n in range(WAKE_SLOTS + 2)), set(), _one)
        await asyncio.sleep(0)
        line.cancel()
        await _to_the_end()
    run(_once())
    assert len(started) == WAKE_SLOTS
