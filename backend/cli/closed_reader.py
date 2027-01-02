"""Runs a command whose output may go to a reader that leaves early (`tabs deck record 12 | head -3`).

`tabs.py` starts its `main` through `run`. Python raises `BrokenPipeError` when it writes to a pipe nobody reads any more;
left alone it ends in a traceback, which looks like a failure of the command. Standard library only, as all of `tabs`.
"""
from __future__ import annotations

import os
import select
import sys
from collections.abc import Callable

#: How a shell reports a command that SIGPIPE ended (128 + 13), which is how `cat` and the like end here
READER_LEFT_EXIT = 141


def run(main: Callable[[list[str]], int], argv: list[str]) -> int:
    """The exit code of `main(argv)`, or `READER_LEFT_EXIT` when the reader of its output left. A broken pipe of anything
    else than the output is raised as it was."""
    try:
        code = main(argv)
        sys.stdout.flush()
        return code
    except BrokenPipeError:
        if not _reader_left():
            raise
        return READER_LEFT_EXIT


def _reader_left() -> bool:
    """Whether the output is a pipe with no reader. It is then pointed at nothing, since Python writes what it still
    holds once more when it exits."""
    output = sys.stdout.fileno()
    asked = select.poll()
    asked.register(output, select.POLLOUT)   # macOS reports the other side's end only when asked for an event
    if not any(answer & (select.POLLHUP | select.POLLERR) for _, answer in asked.poll(0)):
        return False
    nothing = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nothing, output)
    os.close(nothing)
    return True
