"""Tests of what is read as the close's marks (`rollover/close_marks.py`): which entry of a tier's log.md is the
conversation's, what a destination settles, and which close wins."""
from __future__ import annotations

import json
from pathlib import Path

from backend.rollover import close_marks as cm

CONVERSATION = "c"


def _entry(day: str, turn: str, tab: str | None, *items: str) -> str:
    who = [f"- tab: {tab}"] if tab else []
    return "\n".join([f"## {day} 10:00", f"- 回: {turn}", *who, "### 言われた事", *items, ""])


def _words(tier: Path, day: str, turn: str, times: list[str]) -> None:
    folder = tier / "journal" / day
    folder.mkdir(parents=True, exist_ok=True)
    rows = [{"ts": time, "session": CONVERSATION} for time in times]
    (folder / f"session-{turn}-operator-words.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def test_only_a_destination_after_the_quote_is_a_mark():
    marks = cm.said_marks(["- 1. 10:00 「a → b」", "- 2. 10:01 「c」 →", "- 3. 10:02 「d」 → **まだ**: e",
                           "- 4. 10:03 (3 の途中の形) → 済んだ"])
    assert marks == {3: False, 4: True}


def test_the_entry_is_told_by_its_date_its_turn_and_its_tab():
    log = (_entry("2026-01-01", "01", "ses_a", "- 1. 10:00 「a」 → 済んだ")
           + _entry("2026-01-02", "1", None, "- 1. 10:00 「b」 → 済んだ"))
    assert cm.log_section(log, "2026-01-01", 1, "ses_a") == ["- 1. 10:00 「a」 → 済んだ"]
    assert cm.log_section(log, "2026-01-02", 1, "ses_a") == ["- 1. 10:00 「b」 → 済んだ"]
    assert cm.log_section(log, "2026-01-01", 1, "ses_b") is None
    assert cm.log_section(log, "2026-01-01", 2, "ses_a") is None


def test_the_log_is_read_before_the_journal_and_a_later_close_wins(tmp_path):
    _words(tmp_path, "2026-01-01", "01", ["t1", "t2"])
    _words(tmp_path, "2026-01-02", "01", ["t1"])
    (tmp_path / "log.md").write_text(
        _entry("2026-01-01", "01", "ses_a", "- 1. 10:00 「a」 → まだ: x")
        + _entry("2026-01-02", "01", "ses_a", "- 1. 10:00 「a」 → 済んだ"), encoding="utf-8")
    (tmp_path / "journal" / "2026-01-01" / "session-01.md").write_text(
        "## 言われた事\n\n- 2. 10:01 「b」 → 済んだ\n", encoding="utf-8")
    # The log holds the section of that close, so the journal beside the words is not read: 2 has no mark
    assert cm.close_marks(tmp_path, "ses_a", CONVERSATION) == {"t1": True, "t2": None}


def test_a_log_that_cannot_be_decoded_leaves_every_numbered_prompt_unread(tmp_path, caplog):
    _words(tmp_path, "2026-01-01", "01", ["t1"])
    (tmp_path / "log.md").write_bytes(b"\xff\xfe broken")
    assert cm.close_marks(tmp_path, "ses_a", CONVERSATION) == {"t1": None}
    assert "could not be read" in caplog.text
