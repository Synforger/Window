"""Say how long a heavy run may take on this machine, and stop one that passes that.

Called by heavy_run.py. The minutes are those of `--limit-minutes`, else `default_limit_minutes` of
`<platform root>/config/platform/heavy-run.toml` (60 without the file or the key). A run started in a folder under one
of `no_limit_under` of that file has no limit, and neither has one in a worktree of the client's remote-run
(`<clone>.worktrees/remote-run/`), whose time the machine that asked for it keeps. A file that cannot be read gives no
limit: a run cut by a setting nobody can read costs more than one that goes on.

A run past its limit is stopped as the processes its command started, found by their parents in the process table
(`ps`). Each is known by its id and its start time, so an id the system has given to another process since is left
alone. A process that had left that tree before the limit (its parent had ended already) is not found.
"""

from __future__ import annotations

import contextlib
import math
import os
import signal
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

CONFIG_FILE = Path("config/platform/heavy-run.toml")
DEFAULT_KEY = "default_limit_minutes"
FOLDERS_KEY = "no_limit_under"
DEFAULT_LIMIT_MINUTES = 60.0
#: Seconds between the terminate and the kill.
STOP_GRACE_SECONDS = 10.0
#: The exit code of a run stopped at its limit, the one `timeout` of coreutils ends with.
EXIT_TIME_LIMIT = 124
_POLL_SECONDS = 0.2
_KILL_PASSES = 3
_PS_TIMEOUT_SECONDS = 10.0
_PS_COMMAND = ("ps", "-A", "-o", "pid=,ppid=,stat=,lstart=")


class _Row(NamedTuple):
    """One process of the table: its id, its parent's, its state letters and the time it started, as `ps` writes it."""

    pid: int
    parent: int
    state: str
    started: str


def load_limit_minutes(asked: float | None, platform_root: Path, folder: Path,
                       say: Callable[[str], None]) -> float | None:
    """The minutes a run started in `folder` may take, None for no limit; `asked` is what `--limit-minutes` gave."""
    if asked is not None:
        return asked
    if _is_remote_run_folder(folder):
        return None
    path = platform_root / CONFIG_FILE
    try:
        default, free_folders = _load_config(path)
    except FileNotFoundError:
        return DEFAULT_LIMIT_MINUTES
    except (OSError, ValueError, ImportError, RuntimeError) as error:
        say(f"{path} cannot be read ({error}), so this run has no time limit")
        return None
    here = folder.resolve()
    return None if any(here.is_relative_to(free) for free in free_folders) else default


def stop_started(process: subprocess.Popen[bytes] | subprocess.Popen[str],
                 grace_seconds: float = STOP_GRACE_SECONDS) -> list[int]:
    """Terminate the command and every process it started, kill after `grace_seconds` those still there, and return
    the ids that outlived that (a process of another user). Without a process table only the command itself is
    stopped."""
    rows = _list_processes()
    if rows is None:
        process.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=grace_seconds)
        process.kill()
        return []
    # The command is this process's own child and not yet waited for, so its id is still its own.
    found = _tree_of(rows, {row.pid: row.started for row in rows if row.pid == process.pid})
    _send(found, signal.SIGTERM)
    # A paused process (the machine's memory watcher pauses runs) takes the terminate only once it goes on.
    _send(found, signal.SIGCONT)
    deadline = time.monotonic() + grace_seconds
    while found and time.monotonic() < deadline:
        found = _look_again(process, found)
    for _ in range(_KILL_PASSES):
        if not found:
            break
        _send(found, signal.SIGKILL)
        found = _look_again(process, found)
    process.poll()
    return sorted(found)


def _is_remote_run_folder(folder: Path) -> bool:
    """Whether a folder is in a worktree the client's remote-run made for a run."""
    parts = folder.parts
    return any(above.endswith(".worktrees") and name == "remote-run" for above, name in zip(parts, parts[1:]))


def _load_config(path: Path) -> tuple[float, list[Path]]:
    """The default minutes and the folders without a limit that the file holds; ValueError for another shape."""
    text = path.read_text(encoding="utf-8")
    import tomllib  # Python 3.11 and later

    document = tomllib.loads(text)
    unknown = sorted(set(document) - {DEFAULT_KEY, FOLDERS_KEY})
    if unknown:
        raise ValueError(f"unknown key {', '.join(unknown)}")
    minutes = document.get(DEFAULT_KEY, DEFAULT_LIMIT_MINUTES)
    if type(minutes) not in (int, float) or not math.isfinite(minutes) or minutes <= 0:
        raise ValueError(f"{DEFAULT_KEY} is not a number over 0")
    folders = document.get(FOLDERS_KEY, [])
    if not isinstance(folders, list) or not all(isinstance(folder, str) for folder in folders):
        raise ValueError(f"{FOLDERS_KEY} is not a list of folders")
    expanded = [Path(folder).expanduser() for folder in folders]
    if not all(folder.is_absolute() for folder in expanded):
        raise ValueError(f"{FOLDERS_KEY} holds a folder that does not start with / or ~")
    return float(minutes), [folder.resolve() for folder in expanded]


def _list_processes() -> list[_Row] | None:
    """The processes of the machine, or None when `ps` does not give them."""
    try:
        listed = subprocess.run(_PS_COMMAND, capture_output=True, text=True, check=True, timeout=_PS_TIMEOUT_SECONDS,
                                env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return None
    rows: list[_Row] = []
    for line in listed.stdout.splitlines():
        fields = line.split(None, 3)
        if len(fields) == 4 and fields[0].isdigit() and fields[1].isdigit():
            rows.append(_Row(int(fields[0]), int(fields[1]), fields[2], fields[3].strip()))
    return rows


def _tree_of(rows: list[_Row], known: dict[int, str]) -> dict[int, str]:
    """Those of `known` (id to start time) that still run, with every process they started. An ended process that
    nothing has waited for yet does not run."""
    running = [row for row in rows if not row.state.startswith("Z")]
    found = {row.pid: row.started for row in running if known.get(row.pid) == row.started}
    grew = True
    while grew:
        children = {row.pid: row.started for row in running if row.parent in found and row.pid not in found}
        found.update(children)
        grew = bool(children)
    return found


def _look_again(process: subprocess.Popen[bytes] | subprocess.Popen[str], found: dict[int, str]) -> dict[int, str]:
    """A moment later, what is left of `found` and what that has started since."""
    time.sleep(_POLL_SECONDS)
    process.poll()
    rows = _list_processes()
    if rows is None:
        # No id can be checked now, so only the command itself, which this process knows, is stopped.
        process.kill()
        return {}
    return _tree_of(rows, found)


def _send(found: dict[int, str], signal_number: signal.Signals) -> None:
    """Send a signal to each process found; one that has ended or is another user's is passed over."""
    for pid in found:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal_number)
