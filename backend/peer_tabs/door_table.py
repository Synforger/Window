"""The one table of the doors that are open for a tab of another machine; a door that is not in it is closed. Pure.
Called by `peer_gate.py`.

A door is written as the ledger of the contracts writes it (`contracts/schema/http-endpoints.yaml`). The tab is named
by the `{sid}` of the path, or by `?session_id=` for the doors of a file.
"""
from __future__ import annotations

from dataclasses import dataclass

from starlette.routing import compile_path

from backend.peer_tabs.peer_http import READ_TIMEOUT_SEC, SEND_TIMEOUT_SEC

#: What happens to a request at an open door: passed to the other machine, or answered by this one.
FORWARD = "forward"
ANSWER_HERE = "answer_here"
#: The kinds of body the gate rewrites before it passes a request on.
JSON_BODY = "json"
FORM_BODY = "form"


@dataclass(frozen=True)
class Door:
    """One open door. `is_named_by_query`: the tab is in `?session_id=`, and only `path` and `session_id` go on."""

    method: str
    template: str
    handling: str = FORWARD
    body: str | None = None
    timeout_sec: float = READ_TIMEOUT_SEC
    is_named_by_query: bool = False


DOORS: tuple[Door, ...] = (
    Door("GET", "/jsonl/history/{sid}"),
    Door("POST", "/pty/{sid}/send", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC),
    Door("POST", "/pty/{sid}/send-with-files", body=FORM_BODY, timeout_sec=SEND_TIMEOUT_SEC),
    Door("POST", "/pty/{sid}/send-raw-key", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC),
    Door("POST", "/pty/{sid}/permission/answer", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC),
    Door("POST", "/sessions/{sid}/wake", body=JSON_BODY),
    Door("POST", "/sessions/{sid}/seen", body=JSON_BODY),
    Door("GET", "/file", is_named_by_query=True),
    Door("GET", "/file/raw", is_named_by_query=True),
    Door("GET", "/file/resolve", is_named_by_query=True),
    Door("GET", "/sessions/{sid}/voice", handling=ANSWER_HERE),
    Door("GET", "/sessions/{sid}/voice/engine", handling=ANSWER_HERE),
    Door("POST", "/sessions/{sid}/voice/transcription", handling=ANSWER_HERE),
    Door("POST", "/sessions/{sid}/voice/input", handling=ANSWER_HERE),
    Door("DELETE", "/sessions/{sid}/voice/input", handling=ANSWER_HERE),
)

_PATTERNS = tuple((door, compile_path(door.template)[0]) for door in DOORS)


def open_door(method: str, path: str, tab_id: str) -> Door | None:
    """The open door a request with `method` and `path` for the tab `tab_id` comes to, None when there is none. A tab
    named by the query alone opens only the doors named by it."""
    for door, pattern in _PATTERNS:
        found = pattern.match(path)
        if door.method != method or found is None:
            continue
        if door.is_named_by_query or found.groupdict().get("sid") == tab_id:
            return door
    return None
