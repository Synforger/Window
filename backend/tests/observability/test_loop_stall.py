"""Tests for the report of an event loop that stood still: the stacks name the call that held it."""
from __future__ import annotations

import asyncio
import logging
import time

from backend.observability import loop_stall
from backend.observability.loop_stall import STALL_FILE_NAME, loop_stall_watch, stall_seconds


def _hold_the_loop_with_a_blocking_call(seconds: float) -> None:
    time.sleep(seconds)


def test_a_loop_held_by_a_blocking_call_leaves_the_stacks_and_a_warning(tmp_path, caplog):
    # Intent: a backend that stops answering under load says which call held it, so the cause is named, not guessed.
    async def scenario():
        watch = asyncio.create_task(loop_stall_watch(tmp_path, stall_sec=0.3, beat_sec=0.05))
        await asyncio.sleep(0.2)
        _hold_the_loop_with_a_blocking_call(0.8)
        await asyncio.sleep(0.2)
        watch.cancel()
        try:
            await watch
        except asyncio.CancelledError:
            pass

    with caplog.at_level(logging.WARNING, logger="backend.observability.loop_stall"):
        asyncio.run(scenario())
    report = (tmp_path / STALL_FILE_NAME).read_text(encoding="utf-8")
    assert "Timeout" in report
    assert "_hold_the_loop_with_a_blocking_call" in report
    assert "loop stood still" in report
    assert any("loop stall: the event loop stood still" in r.getMessage() for r in caplog.records)


def test_a_loop_that_keeps_running_writes_nothing(tmp_path):
    async def scenario():
        watch = asyncio.create_task(loop_stall_watch(tmp_path, stall_sec=0.3, beat_sec=0.05))
        await asyncio.sleep(0.5)
        watch.cancel()
        try:
            await watch
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())
    assert (tmp_path / STALL_FILE_NAME).read_text(encoding="utf-8") == ""


def test_the_time_stood_still_is_what_the_loop_slept_past_its_beat():
    assert stall_seconds(10.0, 11.0, 1.0) == 0.0
    assert stall_seconds(10.0, 31.0, 1.0) == 20.0
    assert stall_seconds(10.0, 10.5, 1.0) == 0.0


def _stall_lines(tmp_path, caplog, hold, memory_level=lambda: 2) -> list[str]:
    async def scenario():
        watch = asyncio.create_task(loop_stall_watch(tmp_path, stall_sec=0.6, beat_sec=0.05,
                                                     memory_level=memory_level))
        await asyncio.sleep(0.2)
        hold()
        await asyncio.sleep(0.2)
        watch.cancel()
        try:
            await watch
        except asyncio.CancelledError:
            pass

    with caplog.at_level(logging.WARNING, logger="backend.observability.loop_stall"):
        asyncio.run(scenario())
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("loop stall:")]


def _own_cpu_sec(line: str) -> float:
    return float(line.rsplit("own CPU ", 1)[1].removesuffix("s"))


def test_the_stall_line_tells_a_loop_kept_waiting_from_one_busy_with_its_own_work(tmp_path, caplog):
    def busy():
        until = time.process_time() + 0.9
        while time.process_time() < until:
            pass

    [waited] = _stall_lines(tmp_path, caplog, lambda: time.sleep(1.2))
    caplog.clear()
    [worked] = _stall_lines(tmp_path, caplog, busy)
    assert "; load " in waited and ", memory level 2, " in waited
    assert _own_cpu_sec(waited) < 0.3
    assert _own_cpu_sec(worked) >= 0.8


def test_the_stall_line_comes_out_when_the_machine_cannot_be_measured(tmp_path, caplog, monkeypatch):
    def fail():
        raise OSError("no measure")

    monkeypatch.setattr(loop_stall.os, "getloadavg", fail)
    [line] = _stall_lines(tmp_path, caplog, lambda: time.sleep(1.2), memory_level=fail)
    assert "loop stall: the event loop stood still" in line
    assert "load unknown, memory level unknown, own CPU " in line
