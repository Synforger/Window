"""A message for a fork reaches the tab the fork was made from (`routes/agent_messages.py`), open or closed."""
from __future__ import annotations

import pytest

from backend._common.main_tab import note_closing
from backend._common.state import SessionDef
from backend.tests.routes.test_agent_messages import _send, client, tabs, typed  # noqa: F401  (= fixtures, shared)


@pytest.fixture
def fork(tabs):  # noqa: F811
    """A fork of `ses_receiver`, titled as no other tab is."""
    tabs["ses_fork"] = SessionDef(id="ses_fork", agent_id="agent_a", title="a side talk", created_at=1, parent_id="ses_receiver")
    return tabs


def _reached(typed) -> list[str]:  # noqa: F811
    return [session_id for session_id, _ in typed]


def test_a_message_for_a_fork_reaches_its_main_tab_and_the_sender_is_told(client, fork, typed):  # noqa: F811
    answer = _send(client, to="ses_fork")
    assert answer.status_code == 200 and (answer.json()["to"], answer.json()["fork"]) == ("ses_receiver", "ses_fork")
    assert _send(client, to="a side talk").json()["to"] == "ses_receiver"
    assert _reached(typed) == ["ses_receiver", "ses_receiver"]


def test_a_message_for_a_closed_fork_reaches_its_main_tab(client, fork, typed):  # noqa: F811
    note_closing("ses_fork")
    del fork["ses_fork"]
    assert _send(client, to="ses_fork").json()["to"] == "ses_receiver"
    assert _reached(typed) == ["ses_receiver"]


def test_a_message_for_a_main_tab_says_nothing_of_a_fork(client, fork, typed):  # noqa: F811
    assert "fork" not in _send(client).json() and _reached(typed) == ["ses_receiver"]


def test_a_fork_writes_to_its_main_tab_and_the_main_tab_cannot_write_to_its_fork(client, fork, typed):  # noqa: F811
    assert _send(client, to="ses_receiver", **{"from": "ses_fork"}).json()["to"] == "ses_receiver"
    refused = _send(client, to="ses_fork", **{"from": "ses_receiver"})
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "agent_message_to_self"
    assert _reached(typed) == ["ses_receiver"]


def test_the_report_of_a_child_reaches_the_fork_that_opened_it_until_the_fork_is_closed(client, fork, typed):  # noqa: F811
    fork["ses_kid"] = SessionDef(id="ses_kid", agent_id="agent_a", title="kid", created_at=2, parent_id="ses_fork", child=True)
    assert _send(client, to="ses_fork", **{"from": "ses_kid"}).json()["to"] == "ses_fork"
    note_closing("ses_fork")
    del fork["ses_fork"]
    assert _send(client, to="ses_fork", **{"from": "ses_kid"}).json()["to"] == "ses_receiver"
    assert _reached(typed) == ["ses_fork", "ses_receiver"]
