"""Whether the guard of this machine reads the line that names a Deck row (`_common/typed_words.py`). Words written on a
row's screen are typed bare, with that line, only to a guard that reads it: one that does not would take "send it"
written there for the order to send. Called by `talk_delivery.py` at each typing, since the guard's checkout moves while
the backend runs. The guard is never run here: its file is read.
"""
from __future__ import annotations

from backend._common.typed_words import reads_row_line
from backend.cli.guard_questions import PEERS

#: The guard's file that judges an order, beside the one the client asks about tabs
GUARD_ORDER = PEERS.with_name("order.py")

# the file as it was last read, by its path, time and size, and what was found
_last_read: tuple[tuple[str, int, int], bool] | None = None


def guard_reads_row_line() -> bool:
    """Whether the guard of this machine reads the line that names a row. False when that cannot be told."""
    global _last_read
    try:
        found = GUARD_ORDER.stat()
        file = (str(GUARD_ORDER), found.st_mtime_ns, found.st_size)
        if (last := _last_read) is None or last[0] != file:
            last = _last_read = (file, reads_row_line(GUARD_ORDER.read_text(encoding="utf-8")))
    except (OSError, SyntaxError, ValueError):
        return False
    return last[1]

