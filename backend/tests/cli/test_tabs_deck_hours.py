"""`tabs deck` and the hours of a task: the call `--estimate-why` makes, and the one line that says where the hours came from."""
from __future__ import annotations

from backend.cli.deck_plan import plan_of
from backend.cli.deck_text import hours_line


def test_add_set_and_start_send_the_reason_with_the_hours() -> None:
    added = plan_of("add", ["task", "T", "--estimate-hours", "1", "--estimate-why", "why"], "ses_a", "conv-1")
    changed = plan_of("set", ["5", "--estimate-hours", "1", "--estimate-why", "why"], "ses_a", "conv-1")
    started = plan_of("start", ["5", "--estimate-hours", "1", "--estimate-why", "why"], "ses_a", "conv-1")

    assert added.body["fields"]["estimate_why"] == changed.body["changes"]["estimate_why"] == "why"
    assert started.first.body["changes"] == {"estimate_hours": 1.0, "estimate_why": "why"}


def test_each_source_of_the_hours_is_said_in_one_line() -> None:
    row = {"level": "task", "estimate_hours": 0.4, "estimate_source": "records", "estimate_read": {"hours": 1.0},
           "estimate_basis": {"factor": 0.4, "count": 60}}

    assert hours_line(row) == "時間 0.4 (タブの読み 1.0 × 0.40。 済んだ行 60 件から)"
    assert hours_line({**row, "estimate_basis": {"factor": 1.0, "count": 0}}) == "時間 0.4 (タブの読み 1.0。 済んだ行が足りないのでそのまま)"
    assert hours_line({**row, "estimate_source": "tab", "estimate_why": "it is wide"}) == "時間 0.4 (タブの値。 理由: it is wide)"
    assert hours_line({**row, "estimate_source": "operator"}) == "時間 0.4 (操作者の値)"
    assert hours_line({**row, "estimate_source": None}) is None
