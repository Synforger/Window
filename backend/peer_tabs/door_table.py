"""The one table of the doors that are open for a tab of another machine; a door that is not in it is closed. Pure.
Called by `peer_gate.py`.

A door is written as the ledger of the contracts writes it (`contracts/schema/http-endpoints.yaml`). The tab is named
by the `{sid}` of the path, or by `?session_id=` for the doors that hold no tab id (a file's, the favorites'). The doors
of a new tab, which is not there yet, name the machine instead, by `?peer=`.
"""
from __future__ import annotations

from dataclasses import dataclass

from starlette.routing import compile_path

from backend.peer_tabs.peer_http import READ_TIMEOUT_SEC, SEND_TIMEOUT_SEC

#: What happens to a request at an open door: passed to the other machine, answered by this one, passed on with the
#: answer handed back as it comes (a file, a page's asset), turned to the address of the other machine's page here, or
#: kept in this machine's list (a pin), or put together here from what the other machine answers (its extensions).
FORWARD = "forward"
ANSWER_HERE = "answer_here"
PIN_HERE = "pin_here"
DOWNLOAD = "download"
PAGE = "page"
OPEN_PAGE = "open_page"
EXTENSIONS = "extensions"
#: The address of a page of the other machine on this one (`/file/peer-view/<tab>/<full path there>`), so that what a
#: page names beside itself is asked of the same machine.
PAGE_PREFIX = "/file/peer-view/"
#: The kinds of body the gate rewrites before it passes a request on.
JSON_BODY = "json"
FORM_BODY = "form"
#: What the gate does with a 200 answer before the screen gets it: the answer is the row of a tab (kept in the list and
#: answered as this screen lists it), the tab is gone (taken off the list), or only the tab's entry of the settings
#: crosses.
TAB_ROW = "tab_row"
TAB_CLOSED = "tab_closed"
TAB_SETTINGS = "tab_settings"
#: The answer is the row of a tab made from this screen: remembered, so that it is listed whatever its tier.
TAB_MADE = "tab_made"
#: How long to wait for the answer of closing a tier: the other machine moves a folder with its history.
CLOSE_TIMEOUT_SEC = 180.0
#: How long to wait for a conversation's history, which a busy machine takes long to put together. The screen waits 40
#: seconds for it (`frontend/src/features/chat/historyCatchUp.js`), so that this backend gives up first and says why.
HISTORY_TIMEOUT_SEC = 35.0


@dataclass(frozen=True)
class Door:
    """One open door. `is_named_by_query`: the tab is in `?session_id=`, and only `path` and `session_id` go on.
    `is_named_by_peer`: the machine is in `?peer=`, and no query goes on.
    `is_message`: its body is what the operator says to the tab, which gets `[aloud]` while a speaker here is on.
    `changes_list`: the other machine's tab list is read again at once. `carried`: headers that cross at this door
    besides the ones that cross at every door."""

    method: str
    template: str
    handling: str = FORWARD
    body: str | None = None
    timeout_sec: float = READ_TIMEOUT_SEC
    is_named_by_query: bool = False
    is_named_by_peer: bool = False
    effect: str | None = None
    changes_list: bool = False
    carried: tuple[str, ...] = ()
    is_message: bool = False


DOORS: tuple[Door, ...] = (
    Door("GET", "/jsonl/history/{sid}", timeout_sec=HISTORY_TIMEOUT_SEC),
    Door("WS", "/ws/pty/{sid}"),  # the terminal: joined, not passed on (`peer_socket.py`)
    Door("POST", "/pty/{sid}/send", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC, is_message=True),
    Door("POST", "/pty/{sid}/send-with-files", body=FORM_BODY, timeout_sec=SEND_TIMEOUT_SEC, is_message=True),
    Door("POST", "/pty/{sid}/send-raw-key", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC),
    Door("POST", "/pty/{sid}/permission/answer", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC),
    Door("POST", "/sessions/{sid}/wake", body=JSON_BODY),
    Door("POST", "/sessions/{sid}/seen", body=JSON_BODY),
    Door("POST", "/sessions/{sid}/pin", handling=PIN_HERE),
    Door("PATCH", "/sessions/{sid}", body=JSON_BODY, effect=TAB_ROW, changes_list=True),
    Door("DELETE", "/sessions/{sid}", timeout_sec=SEND_TIMEOUT_SEC, effect=TAB_CLOSED, changes_list=True),
    Door("POST", "/sessions/{sid}/fork", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC, effect=TAB_ROW,
         changes_list=True),
    Door("POST", "/sessions/{sid}/restart", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC, changes_list=True),
    Door("POST", "/sessions/{sid}/account", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC, effect=TAB_ROW,
         changes_list=True),
    Door("GET", "/sessions/{sid}/note"),
    # without `If-Match` a save would silently overwrite what the tab wrote into its memo meanwhile
    Door("PUT", "/sessions/{sid}/note", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC, carried=("if-match",)),
    Door("GET", "/sessions/{sid}/subagents"),
    Door("GET", "/sessions/{sid}/workflows/{run_id}/agents"),
    Door("GET", "/sessions/{sid}/subagents/{agent_id}/transcript"),
    Door("GET", "/accounts", is_named_by_query=True),
    Door("GET", "/accounts", is_named_by_peer=True),
    Door("POST", "/sessions", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC, is_named_by_peer=True, effect=TAB_MADE,
         changes_list=True),
    Door("GET", "/settings", is_named_by_query=True, effect=TAB_SETTINGS),
    Door("POST", "/tiers/close", body=FORM_BODY, timeout_sec=CLOSE_TIMEOUT_SEC, is_named_by_query=True,
         changes_list=True),
    Door("GET", "/task-output", is_named_by_query=True),
    Door("GET", "/extensions", handling=EXTENSIONS, is_named_by_query=True),
    Door("GET", "/favorites", is_named_by_query=True),
    Door("POST", "/favorites", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC, is_named_by_query=True),
    Door("DELETE", "/favorites", timeout_sec=SEND_TIMEOUT_SEC, is_named_by_query=True),
    Door("GET", "/file", is_named_by_query=True),
    Door("GET", "/file/raw", is_named_by_query=True),
    Door("GET", "/file/resolve", is_named_by_query=True),
    Door("GET", "/files/tree", is_named_by_query=True),
    Door("PUT", "/file", body=JSON_BODY, timeout_sec=SEND_TIMEOUT_SEC, is_named_by_query=True),
    Door("GET", "/file/open", handling=OPEN_PAGE, is_named_by_query=True),
    Door("GET", PAGE_PREFIX + "{sid}/{path:path}", handling=PAGE, timeout_sec=SEND_TIMEOUT_SEC),
    Door("GET", "/file/download/check", is_named_by_query=True),
    Door("GET", "/file/download", handling=DOWNLOAD, timeout_sec=SEND_TIMEOUT_SEC, is_named_by_query=True),
    Door("GET", "/sessions/{sid}/voice", handling=ANSWER_HERE),
    Door("GET", "/sessions/{sid}/voice/engine", handling=ANSWER_HERE),
    # read aloud here; the doors of a conversation and of a call stay shut
    Door("POST", "/sessions/{sid}/voice/utterances", handling=ANSWER_HERE),
    Door("POST", "/sessions/{sid}/voice/synthesis", handling=ANSWER_HERE),
    Door("POST", "/sessions/{sid}/voice/reading", handling=ANSWER_HERE),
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
        if door.method != method or found is None or door.is_named_by_peer:
            continue
        if door.is_named_by_query or found.groupdict().get("sid") == tab_id:
            return door
    return None


def open_peer_door(method: str, path: str) -> Door | None:
    """The door named by the machine that a request with `method` and `path` comes to, None when there is none."""
    return next((door for door, pattern in _PATTERNS
                 if door.is_named_by_peer and door.method == method and pattern.match(path)), None)
