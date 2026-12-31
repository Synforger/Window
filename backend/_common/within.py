"""Waits for something for a limited time without losing a cancel. Used wherever the backend would call `asyncio.wait_for`.

`asyncio.wait_for` of Python 3.11 swallows a cancel that lands in the turn of the event loop in which what it waited for
has come (mended in 3.12): the task that was cancelled goes on, and a loop that waits again stays for good.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TypeVar

Result = TypeVar("Result")


async def within(awaited: Awaitable[Result], limit_sec: float | None) -> Result:
    """The result of `awaited`. Past `limit_sec` (None: no limit) it is cancelled and `TimeoutError` is raised."""
    async with asyncio.timeout(limit_sec):
        return await awaited
