"""`tabs deck` and the hours of a task: the call `--estimate-why` makes, and the one line that says where the hours came from."""
from __future__ import annotations

from backend.cli.deck_plan import plan_of
from backend.cli.deck_text import estimate_line


def test_add_set_and_start_send_the_reason_with_the_hours() -> None:
    added = plan_of("add", ["task", "T", "--estimate-hours", "1", "--estimate-why", "why"], "ses_a", "conv-1")
    changed = plan_of("set", ["5", "--estimate-hours", "1", "--estimate-why", "why"], "ses_a", "conv-1")
    started = plan_of("start", ["5", "--estimate-hours", "1", "--estimate-why", "why"], "ses_a", "conv-1")

    assert added.body["fields"]["estimate_why"] == changed.body["changes"]["estimate_why"] == "why"
    assert started.first.body["changes"] == {"estimate_hours": 1.0, "estimate_why": "why"}


def test_the_three_estimates_are_said_in_one_line_with_where_they_came_from() -> None:
    row = {"level": "task", "estimate_head_pct": 0.05, "estimate_children_pct": 0.12, "estimate_hours": 0.4, "estimate_source": "records",
           "estimate_read": {"hours": 1.0}, "estimate_basis": {"factor": 0.4, "count": 60, "head": {"factor": 0.48, "read": 0.1, "count": 60},
                                                               "children": {"factor": 0.41, "read": 0.3, "count": 60}}}

    assert estimate_line(row) == ("見積もり 頭 0.05% (読み 0.10 × 0.48)・子 0.12% (読み 0.30 × 0.41)・時間 0.4 (読み 1.0 × 0.40)。 済んだ行 60 件から")
    assert estimate_line({**row, "estimate_basis": None, "estimate_source": "tab", "estimate_why": "it is wide"}) == (
        "見積もり 頭 0.05%・子 0.12%・時間 0.4。 タブの値 (理由: it is wide)")
    assert estimate_line({**row, "estimate_basis": None, "estimate_source": "operator"}).endswith("操作者の値を含む")
    assert estimate_line({**row, "estimate_source": None}) is None
