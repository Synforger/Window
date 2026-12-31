"""The one line the error log gets when the client stops waiting for a claude it was starting.

`input_ready.note_give_up` calls it for every such wait. The line says which wait gave up, what kind of launch had
been typed, what the tab's pane held and what the launch had stopped at (`launch_stall`), so that the next tab that
does not start can be explained. The pane is looked at once, at the give up. Nothing of its screen is copied: it may
show the conversation.
"""
from __future__ import annotations

import asyncio
import logging
import re
import subprocess

from backend.terminal import launch_stall
from backend.terminal.ansi_text import strip_ansi
from backend.terminal.launch_stall import PaneLook, Stall

logger = logging.getLogger(__name__)

#: How long one tmux command of the look may take. It is run once, beside the event loop, often on a loaded machine.
_TMUX_TIMEOUT_SEC = 10.0
#: How long `ps` may take to say which processes hold the pane's terminal.
_PS_TIMEOUT_SEC = 5.0
#: How long a caller waits for the name (`why_of`): a look took 0.24 to 0.5 s at a load of about 97, so twice that.
#: What the caller does about the given up launch is not held back by a slower one.
WHY_WAIT_SEC = 1.0
# A name of a process as written in the log: a process may rename itself to any words.
_PLAIN_NAME = re.compile(r"[A-Za-z0-9._+-]{1,32}")

_writing: set[asyncio.Task] = set()
# The line of each tab that is still being written, for the caller that wants its name (`why_of`).
_by_tab: dict[str, asyncio.Task[str]] = {}


def write_later(session_id: str, *, wait: str, waited_sec: float, typed: str, since_launch_sec: float | None) -> None:
    """Look at the tab's pane and write the line, beside the caller: what the caller does next does not wait for it.
    `since_launch_sec` is how long ago the launch in flight began, None when none is in flight."""
    task = asyncio.get_running_loop().create_task(_write(session_id, wait, waited_sec, typed, since_launch_sec))
    _writing.add(task)
    _by_tab[session_id] = task
    task.add_done_callback(lambda done: _forget(session_id, done))


async def why_of(session_id: str) -> str | None:
    """The name of what the tab's launch stopped at, from the line being written for it; None when none is, or when it
    is not written within `WHY_WAIT_SEC` (it still is, later). Ask right after the wait that gave up, before anything
    else is awaited: a written line is forgotten."""
    task = _by_tab.get(session_id)
    if task is None:
        return None
    done, _ = await asyncio.wait({task}, timeout=WHY_WAIT_SEC)
    return task.result() if done else None


async def written() -> None:
    """Wait for the lines still being written (= a test reads the log after it)."""
    if _writing:
        await asyncio.gather(*_writing)


def _forget(session_id: str, done: asyncio.Task) -> None:
    _writing.discard(done)
    if _by_tab.get(session_id) is done:
        del _by_tab[session_id]


async def _write(session_id: str, wait: str, waited_sec: float, typed: str, since_launch_sec: float | None) -> str:
    try:
        look = await asyncio.to_thread(_look, session_id)
        pane, claude = "yes" if look.has_terminal else "no", "yes" if look.runs_claude else "no"
        stall = launch_stall.read_stall(look, typed)
    except Exception:
        logger.debug("the pane of a given up launch could not be looked at session=%s", session_id, exc_info=True)
        look, pane, claude, stall = None, "unknown", "unknown", Stall(launch_stall.UNKNOWN)
    logger.warning("gave up waiting for claude: session=%s wait=%s waited=%.0fs typed=%s pane=%s claude=%s why=%s%s"
                   " front=%s since_launch=%s lines=%s window=%s",
                   session_id, wait, waited_sec, typed, pane, claude, stall.why,
                   "" if stall.exit_status is None else f" exit={stall.exit_status}",
                   _plain_name(look.front if look else None),
                   "none" if since_launch_sec is None else f"{since_launch_sec:.0f}s",
                   "none" if stall.line_count is None else stall.line_count,
                   stall.window or "none")
    return stall.why


def _plain_name(name: str | None) -> str:
    if not name:
        return "none"
    return name if _PLAIN_NAME.fullmatch(name) else "other"


def _look(session_id: str) -> PaneLook:
    """What the tab's pane holds now. Blocks on tmux and the process table."""
    # pty_discover and runner read input_ready, which calls this module.
    from backend.terminal.pty_discover import scan_panes  # noqa: PLC0415
    from backend.terminal.runner import _run_tmux, _tmux_session_name, capture_pane_ansi_tail  # noqa: PLC0415
    state = scan_panes([session_id])[session_id]
    if state.has_session and state.runs_claude is None:
        raise RuntimeError("the claude of the pane cannot be read")
    if not state.has_session:
        # `scan_panes` also answers "no session" when tmux did not answer in its short time.
        asked = _run_tmux("has-session", "-t", _tmux_session_name(session_id), timeout=_TMUX_TIMEOUT_SEC)
        if asked is None or asked.returncode == 0:
            raise RuntimeError("tmux does not tell whether the tab has a session")
        return PaneLook(has_terminal=False, runs_claude=bool(state.runs_claude))
    shell_pid, front = _pane_process(session_id)
    screen = capture_pane_ansi_tail(session_id)
    return PaneLook(has_terminal=True, runs_claude=bool(state.runs_claude),
                    shell_in_front=None if shell_pid is None else _holds_the_terminal(shell_pid),
                    front=front, screen=None if screen is None else strip_ansi(screen))


def _pane_process(session_id: str) -> tuple[int | None, str | None]:
    """The pid of the pane's shell and the name of the process in front of it, None each when tmux does not tell."""
    from backend.terminal.runner import _run_tmux, _tmux_session_name  # noqa: PLC0415
    told = _run_tmux("display-message", "-p", "-t", _tmux_session_name(session_id),
                     "#{pane_pid}\t#{pane_current_command}", text=True, timeout=_TMUX_TIMEOUT_SEC)
    if told is None or told.returncode != 0:
        return None, None
    pid, _, front = told.stdout.strip().partition("\t")
    return (int(pid) if pid.isdigit() else None), (front or None)


def _holds_the_terminal(pid: int) -> bool | None:
    """Whether the process `pid` is in the foreground of its terminal (= a shell at its prompt, not one that waits for a
    command it runs, also when that command is a shell script). None when `ps` does not tell."""
    try:
        told = subprocess.run(["ps", "-o", "pgid=,tpgid=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=_PS_TIMEOUT_SEC)
    except (subprocess.TimeoutExpired, OSError):
        return None
    groups = told.stdout.split()
    return None if told.returncode != 0 or len(groups) != 2 else groups[0] == groups[1]
