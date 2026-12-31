"""`GET /platform-update` (= `backend/routes/platform_update.py`): the repositories of the update's record that are behind
past their line, and an empty list for a record that is missing or broken."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend._common import paths
from backend._generated import http_endpoints as declared
from backend.routes import platform_update as platform_update_routes


def _client(root, monkeypatch) -> TestClient:
    monkeypatch.setattr(paths, "PLATFORM_ROOT", root)
    app = FastAPI()
    app.include_router(platform_update_routes.router)
    return TestClient(app)


def _since(seconds_ago: float) -> str:
    return datetime.fromtimestamp(time.time() - seconds_ago, timezone.utc).astimezone().isoformat(timespec="seconds")


def _write(root, text: str) -> None:
    record = root / "state/platform/update.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(text, encoding="utf-8")


def _answer(client: TestClient) -> dict:
    response = client.get("/platform-update")
    assert response.status_code == 200
    declared.GetPlatformUpdateResponse.model_validate(response.json())
    return response.json()


def test_only_what_is_past_its_line_is_answered_with_the_record_s_words(tmp_path, monkeypatch):
    since = _since(3700)
    _write(tmp_path, json.dumps({"repos": {
        "guard-dispatcher": {"stalled": {"why": "ci-red", "since": since, "runs": 6}},
        "too-new": {"stalled": {"why": "build-failed", "since": _since(25 * 60), "runs": 2}},
        "still-waiting": {"stalled": {"why": "ci-pending", "since": _since(2 * 3600), "runs": 12}},
        "up-to-date": {"applied": "abc"},
    }}))
    assert _answer(_client(tmp_path, monkeypatch)) == {
        "stalled": [{"repo": "guard-dispatcher", "why": "ci-red", "since": since, "runs": 6}]}


@pytest.mark.parametrize("text", [None, "", "{", "[]", "{}", '{"repos": []}', '{"repos": {"tool": "text"}}',
                                  '{"repos": {"tool": {"stalled": {"why": "ci-red", "since": "yesterday", "runs": 1}}}}',
                                  '{"repos": {"tool": {"stalled": {"why": "ci-red", "runs": 1}}}}'])
def test_a_missing_or_broken_record_is_an_empty_list(tmp_path, monkeypatch, text):
    if text is not None:
        _write(tmp_path, text)
    assert _answer(_client(tmp_path, monkeypatch)) == {"stalled": []}


def test_a_broken_entry_is_left_out_alone(tmp_path, monkeypatch):
    _write(tmp_path, json.dumps({"repos": {
        "broken": {"stalled": {"why": None, "since": _since(7200), "runs": 1}},
        "kept": {"stalled": {"why": "diverged", "since": _since(7200), "runs": 4}},
    }}))
    assert [s["repo"] for s in _answer(_client(tmp_path, monkeypatch))["stalled"]] == ["kept"]
