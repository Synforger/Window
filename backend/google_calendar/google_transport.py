"""The requests to Google, over the standard library. Used by `access_tokens.py`, `calendar_reader.py`, `change_reader.py`
and `event_writer.py`.

A failure comes back as a `CalendarFailure` that names its kind only, with the original error cut off: the message of an
error of `urllib` can hold the URL, and the URL of a calendar's events holds the calendar's address.
"""
from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request

from backend.google_calendar.calendar_failure import CalendarFailure

TOKEN_URL = "https://oauth2.googleapis.com/token"
API_URL = "https://www.googleapis.com/calendar/v3"
#: How long one request waits for Google to answer.
TIMEOUT_SEC = 8


def send(request: urllib.request.Request, timeout_sec: float) -> bytes:
    """Send `request` and read the whole answer. The one place that reaches the network."""
    with urllib.request.urlopen(request, timeout=timeout_sec) as response:
        return response.read()


def post_form(url: str, fields: dict[str, str]) -> dict:
    """POST `fields` to `url` as a form and read the JSON object it answers (the token's door)."""
    request = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(), method="POST")
    return _ask(request, "token")


def get_json(path: str, query: dict[str, str], access_token: str) -> dict:
    """GET `path` of the calendar API with `query`, as the owner of `access_token`, and read the JSON object."""
    url = f"{API_URL}{path}?{urllib.parse.urlencode(query)}"
    return _ask(urllib.request.Request(url, headers={"Authorization": f"Bearer {access_token}"}), "api")


def send_json(method: str, path: str, query: dict[str, str], access_token: str, *, body: dict | None = None,
              if_match: str | None = None) -> dict:
    """Send `method` to `path` of the calendar API with `query` and, when given, `body` as JSON; `if_match` makes Google
    refuse the request (412) when the resource has another version by now. An answer with no content is an empty object."""
    url = f"{API_URL}{path}?{urllib.parse.urlencode(query)}"
    headers = {"Authorization": f"Bearer {access_token}"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    if if_match is not None:
        headers["If-Match"] = if_match
    return _ask(urllib.request.Request(url, data=data, headers=headers, method=method), "api")


def _ask(request: urllib.request.Request, step: str) -> dict:
    try:
        raw = send(request, TIMEOUT_SEC)
        # a deletion is answered with no content
        answer = json.loads(raw) if raw or request.get_method() != "DELETE" else {}
    except urllib.error.HTTPError as error:
        raise CalendarFailure(f"{step}_http_{error.code}", error.code) from None
    except TimeoutError:
        raise CalendarFailure(f"{step}_timeout") from None
    except (OSError, http.client.HTTPException):
        raise CalendarFailure(f"{step}_network") from None
    except ValueError:
        raise CalendarFailure(f"{step}_bad_answer") from None
    if not isinstance(answer, dict):
        raise CalendarFailure(f"{step}_bad_answer")
    return answer
