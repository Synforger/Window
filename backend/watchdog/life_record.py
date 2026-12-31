"""Reads and writes the backend's record of its own process (JSON). `backend/main.py` keeps it while it runs
(`life_recorded`), watch_run reads it: it is how the watchdog tells a restart from a backend that stood still."""
from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path

from backend.watchdog.backend_life import BackendLife, ProcessStop

logger = logging.getLogger(__name__)

LIFE_FILE_NAME = "backend-life.json"


def life_file_in(data_dir: Path) -> Path:
    """Where the record is in the client's data folder. The backend and its watchdog find each other here."""
    return data_dir / "watchdog" / LIFE_FILE_NAME


@contextmanager
def life_recorded(path: Path) -> Iterator[Callable[[], None]]:
    """Record that this process is the one that runs now, and give the call that records that it was told to stop. The
    caller runs it at the stop signal. Entered before the port is listened on, so the first answer finds the record."""
    pid = os.getpid()
    save_start(path, pid=pid)
    yield lambda: save_stop(path, pid=pid, now=time.time())


def load_life(path: Path) -> BackendLife | None:
    """The record in `path`; `None` for a file that is missing, broken or of another shape."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        previous = raw["previous_stop"]
        stopping_at = raw["stopping_at"]
        return BackendLife(
            pid=int(raw["pid"]),
            stopping_at=None if stopping_at is None else float(stopping_at),
            previous_stop=None if previous is None else ProcessStop(int(previous["pid"]), float(previous["at"])),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_start(path: Path, *, pid: int) -> None:
    """Record that the process `pid` started, keeping the stop signal of the process before it when that one had one.
    A record that cannot be written is logged and given up: the backend starts all the same."""
    before = load_life(path)
    stop = None
    if before is not None and before.pid != pid and before.stopping_at is not None:
        stop = ProcessStop(before.pid, before.stopping_at)
    _save(path, BackendLife(pid=pid, previous_stop=stop))


def save_stop(path: Path, *, pid: int, now: float) -> None:
    """Record that the process `pid` was told to stop at `now`. A record of another process is left as it is."""
    life = load_life(path)
    if life is not None and life.pid == pid:
        _save(path, replace(life, stopping_at=now))


def _save(path: Path, life: BackendLife) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        scratch = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        scratch.write_text(json.dumps(asdict(life)), encoding="utf-8")
        os.replace(scratch, path)
    except OSError:
        logger.warning("the backend's life record could not be written: %s", path, exc_info=True)
