"""The mark of a tab that lost its claude in the middle of its work (`_common/lost_mark.py`) as the tab list keeps it."""
from __future__ import annotations

import pytest

import backend._common.state as state_mod
from backend._common.lost_mark import LostMark, LostTask

MARK = LostMark(claude_sid="sid", stop="u1", stopped_at=10.0, found_at=20.0, tasks=(LostTask("b1", "bash", "x"),),
                bookings=("cron 0 3 * * *",), sent_at=30.0, sent_count=2, operator_told_at=40.0)


def test_the_mark_and_the_stop_given_up_on_survive_a_restart_of_the_backend(isolated_state):
    meta = state_mod.register_session("agent_a", title="Tab")
    meta.lost, meta.lost_given_up = MARK, "u0"
    state_mod.save_sessions_meta()
    state_mod.sessions_meta.clear()
    state_mod.sessions_meta.update(state_mod._load_sessions_meta())
    kept = state_mod.sessions_meta[meta.id]
    assert (kept.lost, kept.lost_given_up) == (MARK, "u0")


@pytest.mark.parametrize("raw", [None, "x", {}, {"claude_sid": "s", "stop": "u", "stopped_at": "1", "found_at": 2}])
def test_an_entry_that_holds_no_mark_reads_as_none(raw):
    assert LostMark.from_dict(raw) is None
