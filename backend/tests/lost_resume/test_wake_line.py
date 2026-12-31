"""The line of tabs waiting to be started (`lost_resume/wake_line.py`): what a start that failed or raised leaves, and
that nothing is started once the line is cancelled."""
from __future__ import annotations

import asyncio

from backend.lost_resume.lost_judgement import WAKE_SLOTS, Waking
from backend.lost_resume.wake_line import WakeLine
from backend.tests.async_run import run


async def _to_the_end() -> None:
    """Wait for every task but this one, those the ending ones start too."""
    idle = 0
    while idle < 3:             # what runs when a task ends comes a turn of the loop later, and may start another
        await asyncio.sleep(0)
        if others := asyncio.all_tasks() - {asyncio.current_task()}:
            await asyncio.wait(others)
            idle = 0
        else:
            idle += 1


def _line() -> WakeLine:
    return WakeLine(short_of_memory=lambda: False)


def _starts(started: list[str], answers: dict[str, bool]):
    async def _one(session_id: str) -> bool:
        started.append(session_id)
        return answers.get(session_id, True)
    return _one


def test_a_parent_whose_start_came_to_nothing_holds_its_child_no_more():
    started: list[str] = []
    tabs = (Waking("parent", None, 2.0), Waking("child", "parent", 1.0))

    async def _once():
        line = _line()
        start_of = _starts(started, {"parent": False})
        line.offer(tabs, {"parent"}, start_of)          # the child goes as soon as the start fails
        await _to_the_end()
        first = list(started)
        started.clear()
        line.stop_filling()
        line.offer(tabs[1:], {"parent"}, start_of)      # the next look still finds the parent not up
        await _to_the_end()
        return first, list(started)
    assert run(_once()) == (["parent", "child"], ["child"])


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
