"""A message sent to a tab whose login ended says so in its answer (`routes/agent_messages.py`)."""
from __future__ import annotations

import json
import time

from backend.tab_stop import alert_patrol, stop_reason
from backend.tests.async_run import run
from backend.tests.error_resume.samples import prompt
from backend.tests.routes.test_agent_messages import _send, client, tabs, typed  # noqa: F401 (= fixtures of the door)
from backend.tests.tab_stop.samples import login_row


def test_the_answer_of_a_send_says_the_receiver_is_stopped(client, tabs, typed, tmp_path, monkeypatch):  # noqa: F811
    now = time.time()
    record = tmp_path / "receiver.jsonl"
    record.write_text("".join(json.dumps(row) + "\n" for row in (prompt("go", now - 110), login_row("e1", now - 100))))
    monkeypatch.setattr("backend.error_resume.error_sensors.jsonl_watcher.get_jsonl_for",
                        lambda tab: record if tab == "ses_receiver" else None)

    async def _push(*_args, **_kw):
        pass
    monkeypatch.setattr(alert_patrol, "broadcast_push", _push)
    assert "stopped" not in _send(client).json()
    run(alert_patrol.tick(now))
    assert stop_reason.standing_login_stop("ses_receiver").kind == "login"
    assert _send(client).json()["stopped"] == "login"
