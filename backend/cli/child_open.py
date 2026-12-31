"""How `tabs new` asks for a child tab across a restart of the backend.

The request carries an id of its own, so asking again with it never opens a second tab and never hands the task over
twice (`routes/child_sessions.py`). It is asked again while the backend gives no answer, while it says that it is
stopping, when the stop kept the task from a child that was made, and while the backend only keeps the task in memory
for a claude that is still starting (a restart would drop it). Nothing here calls the backend or reads a file: the
caller gives the call. Standard library only, because `tabs` imports it.

Used by `tabs.py`.
"""
from __future__ import annotations

import time
from collections.abc import Callable

#: How long the backend is asked for, and how long between two asks. A restart takes a few seconds.
WAIT_FOR_SEC = 60.0
LOOK_EVERY_SEC = 2.0
#: The code of a backend that is stopping and has made no tab
STOPPING_CODE = "child_session_backend_stopping"


def open_child(post: Callable[[], tuple[int, object]], *, sleep: Callable[[float], None] = time.sleep,
               clock: Callable[[], float] = time.monotonic) -> tuple[int, object]:
    """Ask with `post` (status 0 = no answer) until the task is in the child's terminal or waiting is of no use. → the
    status and the body to act on: the last answer that named a child, when there was one, else the last answer."""
    deadline = clock() + WAIT_FOR_SEC
    made: tuple[int, object] | None = None
    while True:
        status, body = post()
        if status == 200 and isinstance(body, dict) and body.get("id"):
            made = (status, body)
            if not (body.get("task_owed") if body.get("started") else body.get("stopping")):
                return made
        elif not _passes(status, body):
            return made or (status, body)
        if clock() >= deadline:
            return made or (status, body)
        sleep(LOOK_EVERY_SEC)


def _passes(status: int, body: object) -> bool:
    """Whether the answer is one that a restart explains, so that asking again may be answered."""
    detail = body.get("detail") if isinstance(body, dict) else None
    return status == 0 or (isinstance(detail, dict) and detail.get("code") == STOPPING_CODE)


def missed_line(child: dict, task_file: str) -> str:
    """The line about a child that was made and whose task is not known to be in its terminal, empty when it is."""
    step = next_step(child["id"], task_file)
    if not child.get("started"):
        return f"頼みは渡っていません。 {step}"
    if child.get("task_owed"):
        return f"頼みはまだ子の端末に入っていません。 tabs children の印が消えない時の{step}"
    return ""


def next_step(child: str | None, task_file: str) -> str:
    """The one line that says what to do when the task was not handed over. `child` is the tab that was made, None when
    none is known."""
    if child:
        return f"次の一手: tabs send {child} {task_file}"
    return ("次の一手: backend が戻ったら tabs children を見て、 この子が無ければ tabs new をもう一度打ってください "
            "(頼みが渡っていない子が在れば、 その行の命令を打ってください)")
