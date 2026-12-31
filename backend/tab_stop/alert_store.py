"""Reads and writes what was told about stopped tabs and ending logins, so that a restart of the backend does not tell it
again. Blocking (files).

Used by `alert_patrol.py`, `expiry_alert.py` and `stop_reason.py`.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict

from backend._common import paths
from backend._common.state import atomic_write_text
from backend.tab_stop.alert_judgement import Told

logger = logging.getLogger(__name__)

# Both live in the data folder, looked up when used so that a test's own data folder is the one written.
_STOPS_NAME = "tab_stop_alerts.json"
_EXPIRY_NAME = "login_expiry_alerts.json"


def load_told() -> dict[str, Told]:
    """The tellings about stops that were still holding when last saved."""
    return {key: Told(at=float(value["at"]), login=str(value.get("login", "")))
            for key, value in _load(_STOPS_NAME).items() if isinstance(value, dict) and "at" in value}


def save_told(told: dict[str, Told]) -> None:
    _save(_STOPS_NAME, {key: asdict(telling) for key, telling in told.items()})


def load_told_expiry() -> dict[str, str]:
    """Each login → the mark of the end it was warned about."""
    return {key: str(value) for key, value in _load(_EXPIRY_NAME).items()}


def save_told_expiry(told: dict[str, str]) -> None:
    _save(_EXPIRY_NAME, told)


def _load(name: str) -> dict:
    path = paths.DATA_DIR / name
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.warning("tab stop: %s could not be read; it starts empty", name, exc_info=True)
        return {}
    return data if isinstance(data, dict) else {}


def _save(name: str, data: dict) -> None:
    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_text(paths.DATA_DIR / name, json.dumps(data))
