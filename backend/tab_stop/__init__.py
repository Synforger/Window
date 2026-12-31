"""Why a tab stands still and nothing carries it on (a login that ended, an account problem, a usage limit, the hold
line), and telling the operator and the sender of a message about it. See `docs/reference/tab-stops.md`.

This file imports nothing on purpose: the message door reads `stop_reason.py`, and the patrol (`alert_patrol.py`) sends
through the message door, so an import here would make the two import each other.
"""
