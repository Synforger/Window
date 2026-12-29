"""Keep one line for every heavy run that had to wait, so what the gate cost can be added up afterwards.

Called by heavy_run.py when a run is let in. The lines are in `<platform root>/state/platform/heavy-waits.jsonl`, one
JSON object each: `{"at", "label", "sid", "waited_seconds", "reasons": {"memory", "line", "settle"}}`, the reasons in
seconds. A wait under a second is not kept, and past 1 MB the older half of the lines is dropped. Writing is best
effort: a file that cannot be written changes nothing about the run.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

WAIT_RECORD_FILE = Path("state/platform/heavy-waits.jsonl")
MIN_RECORDED_SECONDS = 1.0
MAX_RECORD_BYTES = 1024 * 1024


def record_wait(platform_root: Path, label: str, sid: str, waited_seconds: float,
                reasons: Mapping[str, float]) -> None:
    """Add the line of one run's wait, unless the wait was under a second."""
    if waited_seconds < MIN_RECORDED_SECONDS:
        return
    line = json.dumps({
        "at": datetime.now().astimezone().isoformat(timespec="seconds"), "label": label, "sid": sid,
        "waited_seconds": round(waited_seconds, 1),
        "reasons": {reason: round(seconds, 1) for reason, seconds in reasons.items()}})
    with contextlib.suppress(OSError):
        _append(platform_root / WAIT_RECORD_FILE, f"{line}\n".encode())


def _append(path: Path, line: bytes) -> None:
    """Add the line under the file's lock, and drop the older half of the lines once the file is too large."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as record:
        fcntl.flock(record, fcntl.LOCK_EX)
        record.write(line)
        record.flush()
        if record.tell() > MAX_RECORD_BYTES:
            record.seek(0)
            lines = record.readlines()
            record.truncate(0)
            record.writelines(lines[len(lines) // 2:])
