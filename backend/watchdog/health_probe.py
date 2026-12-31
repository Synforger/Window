"""Asks the backend's `/healthz` once and says why it did not answer. Called by watch_run."""
from __future__ import annotations

import http.client
import urllib.error
import urllib.request

_ANSWER_STATUS = 200


def why_not_answering(url: str, *, timeout_sec: float) -> str | None:
    """None when `url` answers 200 within `timeout_sec`; else why it does not count as an answer, in words for the log:
    the connection was refused (nothing listens, as during a restart), nothing came in time, or another status came."""
    try:
        with urllib.request.urlopen(url, timeout=timeout_sec) as response:
            return None if response.status == _ANSWER_STATUS else _other_status(response.status)
    except urllib.error.HTTPError as error:
        error.close()
        return _other_status(error.code)
    except (OSError, http.client.HTTPException, ValueError) as error:
        cause = error.reason if isinstance(error, urllib.error.URLError) else error
        if isinstance(cause, ConnectionRefusedError):
            return "connection refused"
        if isinstance(cause, TimeoutError):
            return f"silent for {timeout_sec:g}s"
        return f"request failed: {cause if isinstance(cause, str) else type(cause).__name__}"


def _other_status(status: int) -> str:
    return f"answered {status}, not {_ANSWER_STATUS}"
