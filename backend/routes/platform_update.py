"""The endpoint the screen reads to show the band of the platform's update while a tool is not brought up to date.

It answers the repositories of the update's record that have been behind past their line (`backend/peer_update/
stalled_line.py`), the longest first. A machine with no record, a record that cannot be read, or a machine without the
platform answers an empty list. The endpoint only reads.
"""
from __future__ import annotations

import time

from fastapi import APIRouter

from backend.peer_update.stalled_line import over_line
from backend.peer_update.stalled_record import read_stalled

router = APIRouter()


@router.get("/platform-update")
def get_platform_update() -> dict:
    """`{"stalled": [{"repo", "why", "since", "runs"}]}`, empty while nothing is behind past its line."""
    shown = over_line(read_stalled(), now=time.time())
    return {"stalled": [{"repo": s.repo, "why": s.why, "since": s.since, "runs": s.runs} for s in shown]}
