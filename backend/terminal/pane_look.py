"""One look at every pane and at the process table: one tmux call and one read of the table, however many tabs and
processes are asked about afterwards.

`pty_discover` finds the claude of a tab in it, and `sleep_sensors` the processes under that claude. Who reads many tabs
takes a look for that one reading and drops it with the answer: what stops, types into or puts a tab to sleep reads
afresh.
"""
from __future__ import annotations

import psutil


class PaneLook:
    """The panes of every tab and the children of every process, as they were at one moment."""

    def __init__(self, panes: dict[str, list[int]], children: dict[int, list[psutil.Process]]) -> None:
        self._panes = panes                # tmux session name → pane pids
        self._children = children          # pid → its child processes

    @classmethod
    def take(cls) -> PaneLook | None:
        """Look once. None when tmux does not answer: then each tab is asked by itself, which tells "not known" from
        "none". Blocks, so callers on the event loop run it in a thread."""
        from backend.terminal.runner import USE_TMUX_WRAP, _run_tmux  # noqa: PLC0415
        if not USE_TMUX_WRAP:
            return cls({}, {})
        listed = _run_tmux("list-panes", "-a", "-F", "#{session_name}\t#{pane_pid}", text=True)
        if listed is None or listed.returncode != 0:
            return None
        panes: dict[str, list[int]] = {}
        for line in listed.stdout.splitlines():
            name, _, pid = line.partition("\t")
            if pid.strip().isdigit():
                panes.setdefault(name, []).append(int(pid))
        return cls(panes, _children_by_parent() if panes else {})

    def pane_pids(self, session_id: str) -> list[int]:
        """The pids of the panes of a tab, empty when it has no tmux session."""
        from backend.terminal.runner import _tmux_session_name  # noqa: PLC0415
        return self._panes.get(_tmux_session_name(session_id), [])

    def children_of(self, process: psutil.Process) -> list[psutil.Process]:
        """`process.children()`, answered from the look. As that does, it raises `psutil.NoSuchProcess` for a process
        that has ended and leaves out an ended child. A child started after the look is not in it."""
        if not process.is_running():
            raise psutil.NoSuchProcess(process.pid)
        born = process.create_time()
        # a child older than its parent had its parent's pid before the parent did
        return [child for child in self._children.get(process.pid, [])
                if child.is_running() and born <= child.create_time()]


def _children_by_parent() -> dict[int, list[psutil.Process]]:
    children: dict[int, list[psutil.Process]] = {}
    for pid in psutil.pids():
        try:
            process = psutil.Process(pid)
            children.setdefault(process.ppid(), []).append(process)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            # benign: a process that ended, or that cannot be read, is no tab's claude and no work of one
            continue
    return children
