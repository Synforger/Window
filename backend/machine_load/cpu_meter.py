"""Reads how much of the machine's CPU was busy between two looks, from the counters the operating system keeps for the
whole machine, for `machine_sample.py`. Runs no command and asks for no process.

The CPU% that `ps` gives a process says nothing about a process that has ended and little about one that has just
started, so the sum over `ps` reads a machine that is full of commands of a second or two as half idle. The counters
hold the time every CPU spent busy and idle since the start of the machine, whoever used it, so the difference of two
reads is the mean over the time between them.

macOS answers them with one call (`host_statistics`, HOST_CPU_LOAD_INFO: user, system, idle, nice); Linux writes them in
the first line of `/proc/stat`. It imports nothing outside the standard library, as `memory_level.py` does not: the
Python that runs `tabs` has no psutil.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

logger = logging.getLogger(__name__)

#: The shortest time a mean is taken over: the counters step 100 times a second for each CPU
MIN_WINDOW_SEC = 1.0
#: Where Linux writes the counters
PROC_STAT = Path("/proc/stat")
#: `host_statistics`: the flavor of the CPU counters, how many there are and which one is idle
_HOST_CPU_LOAD_INFO = 3
_MAC_COUNTER_COUNT = 4
_MAC_IDLE = (2,)
#: `/proc/stat`: the columns that count idle time (idle and iowait), and how many columns count no time twice
_LINUX_IDLE = (3, 4)
_LINUX_COLUMN_COUNT = 8
#: Where a counter starts again from 0 (macOS keeps 32 bits of each)
_WRAP = 2 ** 32

#: The handle of the C library and the port of the host, made at the first read (each call for the port would keep one more)
_host: tuple[ctypes.CDLL, int] | None = None


class Ticks(NamedTuple):
    """The counters at one moment, over every CPU: those of the time spent busy and those of the time spent idle."""
    busy: tuple[int, ...]
    idle: tuple[int, ...]


class CpuMeter:
    """The machine's CPU between two looks of one watcher. Each watcher keeps a meter of its own, so that the look of one
    does not shorten the time the other's mean is taken over. Not for two threads at once."""

    def __init__(self, read: Callable[[], Ticks | None] | None = None, *,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> None:
        self._read = read if read is not None else read_ticks
        self._clock = clock
        self._sleep = sleep
        self._mark: tuple[float, Ticks] | None = None

    def start(self) -> None:
        """Begin the time the next mean is taken over, unless an earlier look began it."""
        if self._mark is None and (ticks := self._read()) is not None:
            self._mark = (self._clock(), ticks)

    def read_busy_share(self) -> float | None:
        """The share of the machine's CPU that was busy (0 to 1) since the last look, or since `start`; None when the
        counters cannot be read. Waits until `MIN_WINDOW_SEC` have gone by, and begins the time of the next look."""
        self.start()
        if self._mark is None:
            return None
        began, before = self._mark
        remaining = MIN_WINDOW_SEC - (self._clock() - began)
        if remaining > 0:
            self._sleep(remaining)
        now = self._read()
        self._mark = None if now is None else (self._clock(), now)
        if now is None:
            return None
        busy, idle = _grown(before.busy, now.busy), _grown(before.idle, now.idle)
        return busy / (busy + idle) if busy + idle else None


def read_ticks() -> Ticks | None:
    """The machine's counters now; None on a system that is neither macOS nor Linux, or when they cannot be read."""
    if sys.platform == "darwin":
        return _read_mac_ticks()
    if sys.platform.startswith("linux"):
        return _read_linux_ticks()
    return None


def linux_ticks_of(text: str) -> Ticks | None:
    """The counters of what `/proc/stat` holds; None when its first line is not the one of all the CPUs."""
    fields = text.split("\n", 1)[0].split()
    if len(fields) <= max(_LINUX_IDLE) + 1 or fields[0] != "cpu" or not all(field.isdigit() for field in fields[1:]):
        return None
    return _ticks_of([int(field) for field in fields[1:_LINUX_COLUMN_COUNT + 1]], _LINUX_IDLE)


def _grown(before: tuple[int, ...], now: tuple[int, ...]) -> int:
    """How much the counters grew in all, each read across the place where it starts again."""
    return sum((after - first) % _WRAP for first, after in zip(before, now))


def _ticks_of(counters: list[int], idle_places: tuple[int, ...]) -> Ticks:
    return Ticks(busy=tuple(count for place, count in enumerate(counters) if place not in idle_places),
                 idle=tuple(counters[place] for place in idle_places))


def _read_mac_ticks() -> Ticks | None:
    global _host
    try:
        if _host is None:
            libc = ctypes.CDLL(ctypes.util.find_library("c"))
            libc.mach_host_self.restype = ctypes.c_uint
            _host = libc, libc.mach_host_self()
        libc, host = _host
        counters = (ctypes.c_uint * _MAC_COUNTER_COUNT)()
        count = ctypes.c_uint(_MAC_COUNTER_COUNT)
        if libc.host_statistics(ctypes.c_uint(host), _HOST_CPU_LOAD_INFO, counters, ctypes.byref(count)) != 0:
            return None
    except (OSError, AttributeError):
        logger.debug("the counters of the CPU could not be read")
        return None
    return _ticks_of(list(counters), _MAC_IDLE)


def _read_linux_ticks() -> Ticks | None:
    try:
        return linux_ticks_of(PROC_STAT.read_text(encoding="ascii"))
    except (OSError, UnicodeDecodeError):
        logger.debug("the counters of the CPU could not be read")
        return None
