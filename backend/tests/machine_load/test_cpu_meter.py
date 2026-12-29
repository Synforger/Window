"""The machine's CPU is the mean between two looks of one watcher, read from the machine's own counters
(`machine_load/cpu_meter.py`), so that the commands that came and went between two `ps` runs count too."""
from __future__ import annotations

import subprocess
import sys
import time

import pytest

from backend.machine_load import cpu_meter
from backend.machine_load.cpu_meter import MIN_WINDOW_SEC, CpuMeter, Ticks, linux_ticks_of, read_ticks


class World:
    """A clock that only `sleep` and the test move, and counters the test sets."""

    def __init__(self) -> None:
        self.now = 100.0
        self.ticks: Ticks | None = Ticks(busy=(0, 0), idle=(0,))
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def meter(self) -> CpuMeter:
        return CpuMeter(lambda: self.ticks, clock=lambda: self.now, sleep=self.sleep)


def test_a_look_gives_the_mean_since_the_last_look_and_does_not_wait():
    world = World()
    meter = world.meter()
    meter.start()
    world.now, world.ticks = 160.0, Ticks(busy=(300, 60), idle=(120,))
    assert meter.read_busy_share() == pytest.approx(0.75)
    world.now, world.ticks = 220.0, Ticks(busy=(300, 60), idle=(600,))          # nothing ran since
    assert meter.read_busy_share() == 0.0 and world.slept == []


def test_the_first_look_waits_until_there_is_time_to_take_a_mean_over():
    world = World()
    world.meter().read_busy_share()
    assert world.slept == [MIN_WINDOW_SEC]


def test_starting_again_does_not_cut_the_time_of_a_look_short():
    world = World()
    meter = world.meter()
    meter.start()
    world.now, world.ticks = 160.0, Ticks(busy=(100, 0), idle=(100,))
    meter.start()
    assert meter.read_busy_share() == pytest.approx(0.5)


def test_a_counter_that_started_again_from_0_is_read_across():
    world = World()
    world.ticks = Ticks(busy=(2 ** 32 - 50, 0), idle=(10,))
    meter = world.meter()
    meter.start()
    world.now, world.ticks = 160.0, Ticks(busy=(50, 0), idle=(110,))
    assert meter.read_busy_share() == pytest.approx(0.5)


def test_counters_that_cannot_be_read_give_none_and_the_next_look_starts_anew():
    world = World()
    world.ticks = None
    meter = world.meter()
    assert meter.read_busy_share() is None
    world.ticks = Ticks(busy=(5, 5), idle=(5,))
    meter.start()
    world.now, world.ticks = 160.0, Ticks(busy=(15, 5), idle=(5,))
    assert meter.read_busy_share() == 1.0


def test_linux_s_line_of_all_the_cpus_is_read_without_counting_a_guest_twice():
    text = "cpu  10 1 5 70 4 2 3 5 9 9\ncpu0 1 1 1 1 1 1 1 1 0 0\n"
    assert linux_ticks_of(text) == Ticks(busy=(10, 1, 5, 2, 3, 5), idle=(70, 4))
    assert linux_ticks_of("intr 1 2 3\n") is None and linux_ticks_of("") is None


def test_a_system_without_counters_has_none(monkeypatch):
    monkeypatch.setattr(cpu_meter.sys, "platform", "sunos5")
    assert read_ticks() is None


@pytest.mark.skipif(sys.platform != "darwin" and not sys.platform.startswith("linux"), reason="macOS and Linux only")
def test_the_real_counters_see_commands_that_ended_before_they_could_be_listed():
    meter = CpuMeter()
    meter.start()
    ends = time.monotonic() + MIN_WINDOW_SEC
    while time.monotonic() < ends:
        subprocess.run([sys.executable, "-c", "sum(range(10 ** 6))"], check=True)
    share = meter.read_busy_share()
    assert share is not None and 0 < share <= 1
