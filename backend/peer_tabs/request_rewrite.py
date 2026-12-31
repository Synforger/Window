"""What of a request and of an answer crosses between the two machines. Pure. Called by `peer_gate.py`.

Of the settings only one tab's entry crosses back. `ide_window` names a VS Code window of this machine, so it never
crosses: it is taken out of a JSON body and out of a form. A body that cannot be read is not passed on. A message gets
`[aloud]` here when this machine reads the tab aloud, which the other machine cannot know.
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from email.message import Message
from email.parser import BytesHeaderParser
from urllib.parse import parse_qsl, quote, urlencode

from backend.speech.speech import ALOUD_MARK, mark_voice_input

#: The headers of a request that cross. Everything else stays: who the screen is (Origin, Referer, Cookie,
#: Authorization, Sec-*, X-Forwarded-*) is between the screen and this machine.
CARRIED_REQUEST_HEADERS = frozenset({
    "accept", "content-type", "idempotency-key", "if-modified-since", "if-none-match", "range"})
#: The headers of an answer that come back.
CARRIED_ANSWER_HEADERS = frozenset({
    "accept-ranges", "cache-control", "content-disposition", "content-range", "content-type", "etag", "last-modified",
    "x-content-type-options"})
LOCAL_ONLY_FIELD = "ide_window"
#: The field of a send that holds its words.
WORDS_FIELD = "text"
#: What of a new tab the screen chose crosses, besides the agent.
NEW_TAB_FIELDS = ("account_id", "title")
#: The query of a file's door that crosses.
FILE_QUERY = ("path", "session_id")


def carried_request_headers(headers: Iterable[tuple[bytes, bytes]], also: Iterable[str] = ()) -> list[tuple[str, str]]:
    """The headers of an ASGI request that cross; `also` names the ones that cross at this door besides."""
    carried = CARRIED_REQUEST_HEADERS.union(also)
    named = ((name.decode("latin-1").lower(), value.decode("latin-1")) for name, value in headers)
    return [(name, value) for name, value in named if name in carried]


def carried_answer_headers(headers: Iterable[tuple[str, str]]) -> list[tuple[bytes, bytes]]:
    """The headers of the other machine's answer that come back, as ASGI writes them."""
    return [(name.lower().encode("latin-1"), value.encode("latin-1")) for name, value in headers
            if name.lower() in CARRIED_ANSWER_HEADERS]


def settings_of_tab(body: bytes, tab_id: str) -> bytes:
    """The settings of the other machine cut down to what the menu of the tab `tab_id` reads
    (`tier_accounts.tab_accounts.<tab>`): nothing else of them, no name of a tier, crosses. An answer that does not hold
    it gives an empty table."""
    try:
        entry = json.loads(body)["tier_accounts"]["tab_accounts"][tab_id]
    except (ValueError, KeyError, TypeError):
        entry = None
    table = {} if entry is None else {tab_id: entry}
    return json.dumps({"tier_accounts": {"tab_accounts": table}}, ensure_ascii=False).encode("utf-8")


def download_headers(headers: Iterable[tuple[str, str]]) -> list[tuple[bytes, bytes]]:
    """The headers of an answer that is handed back as it comes: the carried ones and its length."""
    return [(name.lower().encode("latin-1"), value.encode("latin-1")) for name, value in headers
            if name.lower() in CARRIED_ANSWER_HEADERS | {"content-length"}]


def page_headers(headers: Iterable[tuple[str, str]], policy: str) -> list[tuple[bytes, bytes]]:
    """The headers of a page or a page's asset of the other machine. It is served from this machine's address, so this
    machine puts its own `policy` (which shuts the page into an origin of its own) on every one of them."""
    own = (("content-security-policy", policy), ("referrer-policy", "no-referrer"))
    return download_headers(headers) + [(name.encode("latin-1"), value.encode("latin-1")) for name, value in own]


def page_address(tab_id: str, folder: str, name: str) -> str:
    """Where `/file/open` turns to for the file `name` in the other machine's `folder`, relative to `/file/open`."""
    return f"peer-view/{tab_id}/" + quote(f"{folder.rstrip('/')}/{name}".lstrip("/"))


def file_query(query: str, tab_id: str) -> str:
    """The query of a file's door as it crosses: the last `path` the request names, and the tab."""
    values = dict(parse_qsl(query, keep_blank_values=True))
    values["session_id"] = tab_id
    return urlencode([(name, values[name]) for name in FILE_QUERY if name in values])


def new_tab_body(body: bytes, agent: str) -> bytes | None:
    """The body of a new tab as it crosses: the tab is `agent`'s, whatever the screen named, and of the rest only the
    fields of `NEW_TAB_FIELDS` go (a folder of this machine's list means nothing there). None when it cannot be read."""
    try:
        value = json.loads(body)
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None
    crossing = {name: value[name] for name in NEW_TAB_FIELDS if value.get(name)}
    return json.dumps({"agent_id": agent, **crossing}, ensure_ascii=False).encode("utf-8")


def json_without_local_fields(body: bytes) -> bytes | None:
    """The JSON `body` without `ide_window` (the same bytes when it names none), None when it is not JSON."""
    if not body:
        return body
    try:
        value = json.loads(body)
    except ValueError:
        return None
    if not isinstance(value, dict) or LOCAL_ONLY_FIELD not in value:
        return body
    del value[LOCAL_ONLY_FIELD]
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def form_without_local_fields(content_type: str, body: bytes) -> bytes | None:
    """The form `body` without `ide_window`, every other part byte for byte. None when the form cannot be read."""
    if _content_of(content_type).get_content_type() == "application/x-www-form-urlencoded":
        pairs = parse_qsl(body.decode("latin-1"), keep_blank_values=True, encoding="latin-1")
        kept = [(name, value) for name, value in pairs if name != LOCAL_ONLY_FIELD]
        return body if len(kept) == len(pairs) else urlencode(kept, encoding="latin-1").encode("ascii")
    if (form := _multipart(content_type, body)) is None:
        return None
    delimiter, preamble, parts = form
    kept = [part for part in parts if _disposition(part, "name") != LOCAL_ONLY_FIELD]
    if len(kept) == len(parts):
        return body
    return _joined(delimiter, preamble, kept)


def json_marked_aloud(body: bytes) -> bytes:
    """The JSON body of a send with `[aloud]` at the head of its message, by the rule of this machine's own tabs
    (`mark_voice_input`). The same bytes when it is no message (no words, no enter, or the answer to a choice) or its
    words take no mark."""
    try:
        value = json.loads(body)
    except ValueError:
        return body
    if not isinstance(value, dict):
        return body
    words = value.get(WORDS_FIELD)
    if not (isinstance(words, str) and words and value.get("enter")) or value.get("answers_choice") is True:
        return body
    marked = mark_voice_input(words, spoken=False, aloud=True)
    return body if marked == words else json.dumps({**value, WORDS_FIELD: marked}, ensure_ascii=False).encode("utf-8")


def form_marked_aloud(content_type: str, body: bytes) -> bytes:
    """The multipart body of a send with files with `[aloud]` at the head of its words, its files byte for byte. The other
    machine puts the files' line behind the words, so files sent without words get the mark for their words."""
    if (form := _multipart(content_type, body)) is None:
        return body
    delimiter, preamble, parts = form
    at = next((i for i, part in enumerate(parts) if _disposition(part, "name") == WORDS_FIELD), None)
    try:
        words = "" if at is None else parts[at].split(b"\r\n\r\n", 1)[1].decode("utf-8").strip()
    except (IndexError, UnicodeDecodeError):
        return body
    if words:
        marked = mark_voice_input(words, spoken=False, aloud=True)
    else:
        marked = ALOUD_MARK if any(_disposition(part, "filename") for part in parts) else ""
    if marked == words:
        return body
    part = f'\r\nContent-Disposition: form-data; name="{WORDS_FIELD}"\r\n\r\n{marked}'.encode("utf-8")
    if at is None:
        parts.insert(len(parts) - 1, part)  # before the closing mark
    else:
        parts[at] = part
    return _joined(delimiter, preamble, parts)


def _content_of(content_type: str) -> Message:
    header = Message()
    header["content-type"] = content_type
    return header


def _multipart(content_type: str, body: bytes) -> tuple[bytes, bytes, list[bytes]] | None:
    """The delimiter, the preamble and the parts (the last is the closing mark) of a multipart form; None for a body that
    cannot be read as one."""
    header = _content_of(content_type)
    boundary = header.get_param("boundary")
    if header.get_content_type() != "multipart/form-data" or not isinstance(boundary, str) or not boundary:
        return None
    delimiter = b"\r\n--" + boundary.encode("latin-1")
    # The first delimiter has no line break of its own: give it one so that every delimiter reads alike.
    preamble, *parts = (b"\r\n" + body).split(delimiter)
    if not parts or not parts[-1].startswith(b"--"):
        return None
    return delimiter, preamble, parts


def _joined(delimiter: bytes, preamble: bytes, parts: list[bytes]) -> bytes:
    """The body those pieces of `_multipart` make again."""
    return delimiter.join([preamble, *parts])[2:]


def _disposition(part: bytes, name: str) -> str | None:
    """The `name` or `filename` of one part of a multipart body; None for a part without it and for the closing mark."""
    head = part.split(b"\r\n\r\n", 1)[0].lstrip(b" \t")
    if head.startswith(b"--"):
        return None
    headers = BytesHeaderParser().parsebytes(head.removeprefix(b"\r\n"))
    value = headers.get_param(name, header="content-disposition")
    return value if isinstance(value, str) else None
