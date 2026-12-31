"""Reads and writes what was told about stopped tabs and ending logins, and when the logins were asked about, so that a
restart of the backend does not tell or ask again. Blocking (files).

Used by `alert_patrol.py`, `expiry_alert.py`, `expiry_patrol.py` and `stop_reason.py`.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict

from backend._common import paths
from backend._common.state import atomic_write_text
from backend.tab_stop.alert_judgement import Memory, Sighting, Told

logger = logging.getLogger(__name__)

# All live in the data folder, looked up when used so that a test's own data folder is the one written.
_STOPS_NAME = "tab_stop_alerts.json"
_EXPIRY_NAME = "login_expiry_alerts.json"
_LOOKED_NAME = "login_expiry_looks.json"


def load_memory() -> Memory:
    """What the patrol of the stops remembered when it last saved."""
    data = _load(_STOPS_NAME)
    return Memory(told={key: Told(**value) for key, value in data.get("told", {}).items()},
                  stops={key: Sighting(**value) for key, value in data.get("stops", {}).items()},
                  answers={key: Sighting(**value) for key, value in data.get("answers", {}).items()})


def save_memory(memory: Memory) -> None:
    _save(_STOPS_NAME, asdict(memory))


def load_told_expiry() -> dict[str, str]:
    """Each account → the mark of the end it was warned about."""
    return {key: str(value) for key, value in _load(_EXPIRY_NAME).items()}


def save_told_expiry(told: dict[str, str]) -> None:
    _save(_EXPIRY_NAME, told)


def load_looked() -> dict[str, str]:
    """Each account → the day the end of its login was last asked about."""
    return {key: str(value) for key, value in _load(_LOOKED_NAME).items()}


def save_looked(looked: dict[str, str]) -> None:
    _save(_LOOKED_NAME, looked)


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
