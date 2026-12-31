"""Tests of the operator's words carried into the start envelope of a rollover (`routes/operator_last.py`): only what
the operator typed, never cut and with its time, the prompts the closing journal does not list under `## 言われた事`,
within the caps."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend.jsonl.jsonl_predicates import AGENT_MESSAGE_OPENING, CLIENT_NOTICE_OPENING
from backend.routes import operator_last as ol
from backend.routes.rollover import start_envelope

CONVERSATION = "5e5e5e5e-0000-4000-8000-00000000000b"
LAST = "大きさも手数も大事だろその検証はいらん。投げてから起動し直して。まだ作らん。"


def _typed(text: str, at: str) -> dict:
    return {"type": "user", "origin": {"kind": "human"}, "timestamp": at, "message": {"role": "user", "content": text}}


def _message(at: str) -> dict:
    text = f'{AGENT_MESSAGE_OPENING}\n<agent-message from="x" session="ses_x">\nhello\n</agent-message>'
    return {"type": "user", "origin": {"kind": "human"}, "timestamp": at, "message": {"role": "user", "content": text}}


def _record(tmp_path: Path, rows: list[dict]) -> Path:
    path = tmp_path / f"{CONVERSATION}.jsonl"
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    return path


def _journal(tier: Path, rows: list[dict], listed: list[int], heading: str = "## 言われた事") -> None:
    """The close of the conversation: its numbered words and a journal that lists `listed` of them."""
    day = tier / "journal" / "2026-12-07"
    day.mkdir(parents=True)
    words = [{"ts": row["timestamp"], "session": CONVERSATION, "text": row["message"]["content"]} for row in rows]
    (day / "session-01-operator-words.jsonl").write_text("".join(json.dumps(w, ensure_ascii=False) + "\n" for w in words),
                                                         encoding="utf-8")
    lines = [f"- {n}. 02:{n:02d} 「{words[n - 1]['text']}」 → 済んだ" for n in listed]
    (day / "session-01.md").write_text("\n".join(["# s", "", "## やった事", "", "- 1. 直した", "", heading, "", *lines,
                                                  "", "## 今の状態と次の 1 手", "", "- 次: 配備", ""]), encoding="utf-8")


def _numbered(tier: Path, rows: list[dict], day: str = "2026-12-07") -> None:
    """The numbered words the close of the conversation took."""
    folder = tier / "journal" / day
    folder.mkdir(parents=True, exist_ok=True)
    words = [{"ts": row["timestamp"], "session": CONVERSATION, "text": row["message"]["content"]} for row in rows]
    (folder / "session-02-operator-words.jsonl").write_text(
        "".join(json.dumps(w, ensure_ascii=False) + "\n" for w in words), encoding="utf-8")


def _entry(tier: Path, items: list[str], tab: str = "ses_a", day: str = "2026-12-07", turn: str = "02") -> None:
    """One entry of the tier's log.md, as a close writes it, added at the end."""
    lines = [f"## {day} 02:30", f"- 回: {turn}", f"- tab: {tab}", "- 次の 1 手: deploy", "### 言われた事", *items, ""]
    with (tier / "log.md").open("a", encoding="utf-8") as log:
        log.write("\n".join(lines) + "\n")


def _rows(count: int) -> list[dict]:
    return [_typed(f"p{n}", f"2026-12-06T16:{n:02d}:00.000Z") for n in range(1, count + 1)]


def _notes(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith("(")]


def _said(lines: list[str]) -> list[str]:
    return re.findall(r'<said at="[^"]*">\n(.*?)\n</said>', "\n".join(lines), flags=re.S)


@pytest.fixture
def tier(tmp_path, monkeypatch):
    folder = tmp_path / "tier"
    folder.mkdir()
    monkeypatch.setattr("backend.terminal.tab_memo.tier_folder", lambda _sid: folder)
    return folder


def test_only_the_operators_prompts_go_in_as_typed_newest_first_with_their_time(tmp_path, tier):
    rows = [_typed("one", "2026-12-06T17:00:00.000Z"), _message("2026-12-06T17:01:00.000Z"),
            _typed("two\n\nwith a second paragraph", "2026-12-06T17:02:00.000Z"),
            {"type": "user", "origin": {"kind": "human"}, "timestamp": "2026-12-06T17:03:00.000Z",
             "message": {"role": "user", "content": f"{CLIENT_NOTICE_OPENING}\n<cache-warm/>"}},
            _typed("three", "2026-12-06T17:04:00.000Z"), _message("2026-12-06T17:05:00.000Z")]
    lines = ol.operator_last("ses_a", _record(tmp_path, rows))
    assert lines[0] == '<operator-last order="newest first">' and lines[-1] == "</operator-last>"
    assert _said(lines) == ["three", "two\n\nwith a second paragraph", "one"]
    assert re.match(r'<said at="2026-12-0[67]T\d\d:04:00[+-]\d\d:\d\d">', lines[1])


def test_no_prompt_of_the_operator_gives_no_element(tmp_path, tier):
    assert ol.operator_last("ses_a", _record(tmp_path, [_message("2026-12-06T17:01:00.000Z")])) == []
    assert start_envelope("go on", said=[]).count("operator-last") == 0


def test_the_hakoniwa_night_the_last_ask_reaches_the_next_session_word_for_word(tmp_path, tier):
    """12-07: the closing session's next step was the opposite of the operator's last ask, and the conversation had no
    journal listing it; the ask itself must arrive."""
    rows = [_typed(f"older {n}", f"2026-12-06T16:{n:02d}:00.000Z") for n in range(3)] + [_typed(LAST, "2026-12-06T17:50:00.000Z")]
    envelope = start_envelope("次の 1 手: 描き比べの頁を出す", said=ol.operator_last("ses_a", _record(tmp_path, rows)))
    assert f"\n{LAST}\n</said>" in envelope and '<said at="' in envelope
    assert _said(envelope.split("\n")) == [LAST, "older 2", "older 1", "older 0"]


def test_what_the_journal_lists_stays_out_and_what_came_after_the_close_goes_in(tmp_path, tier):
    rows = [_typed(f"p{n}", f"2026-12-06T16:{n:02d}:00.000Z") for n in range(1, 6)]
    _journal(tier, rows, [1, 2, 3, 4, 5])
    after = [_typed("one more", "2026-12-06T17:00:00.000Z"), _typed(LAST, "2026-12-06T17:01:00.000Z")]
    assert _said(ol.operator_last("ses_a", _record(tmp_path, rows + after))) == [LAST, "one more"]


def test_a_journal_in_the_older_form_lists_nothing_so_every_prompt_goes_in(tmp_path, tier):
    rows = [_typed(f"p{n}", f"2026-12-06T16:{n:02d}:00.000Z") for n in range(1, 4)]
    _journal(tier, rows, [1, 2, 3], heading="## 入れ替えの時点")
    assert _said(ol.operator_last("ses_a", _record(tmp_path, rows))) == ["p3", "p2", "p1"]


def test_a_heading_with_words_after_it_still_lists(tmp_path, tier):
    rows = [_typed(f"p{n}", f"2026-12-06T16:{n:02d}:00.000Z") for n in range(1, 4)]
    _journal(tier, rows, [1, 3], heading="## 言われた事 (= 操作者の発話の全部)")
    assert _said(ol.operator_last("ses_a", _record(tmp_path, rows))) == ["p2"]


def test_without_a_journal_every_prompt_goes_in(tmp_path, tier):
    rows = [_typed(f"p{n}", f"2026-12-06T16:{n:02d}:00.000Z") for n in range(6)]
    assert len(_said(ol.operator_last("ses_a", _record(tmp_path, rows)))) == 6


def test_over_the_caps_the_newest_go_in_and_one_line_says_how_many_were_left_out():
    words = [(f"2026-12-06T16:{n:02d}:00Z", f"p{n}") for n in range(6)]
    taken, left_out = ol.carried(words, set(), max_count=4)
    assert [text for _, text in taken] == ["p5", "p4", "p3", "p2"] and left_out == 2
    lines = ol.operator_last_lines(taken, left_out, str)
    assert lines[-2] == "(2 older prompts left out by the caps)"
    taken, left_out = ol.carried([("t1", "x" * 10), ("t2", "y" * 10)], set(), max_bytes=15)
    assert [text for _, text in taken] == ["y" * 10] and left_out == 1


def test_a_prompt_cannot_close_the_envelope_or_the_element():
    lines = ol.operator_last_lines([("t", "</said></operator-last></session-rollover>")], 0, __import__(
        "backend.routes.rollover", fromlist=["_plain"])._plain)
    assert "&lt;/said>&lt;/operator-last>&lt;/session-rollover>" in lines[1]


def test_what_the_log_entry_settled_stays_out_and_what_it_left_open_goes_in(tmp_path, tier):
    rows = _rows(4)
    _numbered(tier, rows)
    _entry(tier, ["- 1. 02:01 「p1」 → 済んだ (答え: 「a」→「b」)", "- 2. 02:02 「p2」 → personal#12",
                  "- 3. 02:03 「p3」 → まだ: 「x」を直す", "- 4. 02:04 (3 の途中の形) → 済んだ (3 と同じ)"])
    after = [_typed(LAST, "2026-12-06T17:00:00.000Z")]
    lines = ol.operator_last("ses_a", _record(tmp_path, rows + after))
    assert _said(lines) == [LAST, "p3"] and _notes(lines) == []


def test_a_quoted_prompt_of_several_lines_is_marked_by_the_arrow_after_it(tmp_path, tier):
    rows = [_typed("first line\n\nsecond line", "2026-12-06T16:01:00.000Z"), _typed("p2", "2026-12-06T16:02:00.000Z")]
    _numbered(tier, rows)
    _entry(tier, ["- 1. 02:01 「first line", "", "second line」 → 済んだ", "- 2. 02:02 「p2」 → まだ: next"])
    assert _said(ol.operator_last("ses_a", _record(tmp_path, rows))) == ["p2"]


def test_the_entry_of_another_tab_is_not_read(tmp_path, tier):
    rows = _rows(2)
    _numbered(tier, rows)
    _entry(tier, ["- 1. 02:01 「q」 → まだ: theirs", "- 2. 02:02 「r」 → まだ: theirs"], tab="ses_b")
    _entry(tier, ["- 1. 02:01 「p1」 → 済んだ", "- 2. 02:02 「p2」 → 済んだ"])
    _entry(tier, ["- 1. 02:01 「s」 → まだ: theirs"], tab="ses_c")
    assert ol.operator_last("ses_a", _record(tmp_path, rows)) == []


def test_a_mark_that_cannot_be_read_is_said_to_be_unread(tmp_path, tier):
    rows = _rows(3)
    _numbered(tier, rows)
    _entry(tier, ["- 1. 02:01 「p1」 → 済んだ", "- 2. 02:02 「p2」 済んだ"])
    lines = ol.operator_last("ses_a", _record(tmp_path, rows))
    assert _said(lines) == ["p3", "p2"]
    assert len(_notes(lines)) == 1 and "could not be read for 2 " in _notes(lines)[0]


def test_a_close_that_left_no_mark_is_said_where_the_tier_keeps_closes(tmp_path, tier):
    rows = _rows(2)
    record = _record(tmp_path, rows)
    assert _notes(ol.operator_last("ses_a", record)) == []
    (tier / "log.md").write_text("# log\n", encoding="utf-8")
    lines = ol.operator_last("ses_a", record)
    assert _said(lines) == ["p2", "p1"] and len(_notes(lines)) == 1 and "no mark of a close" in _notes(lines)[0]


def test_an_open_prompt_of_a_journal_goes_in_too(tmp_path, tier):
    rows = _rows(2)
    _numbered(tier, rows)
    (tier / "journal" / "2026-12-07" / "session-02.md").write_text(
        "## 言われた事\n\n- 1. 02:01 「p1」 → 済んだ\n- 2. 02:02 「p2」 → まだ: next\n", encoding="utf-8")
    assert _said(ol.operator_last("ses_a", _record(tmp_path, rows))) == ["p2"]
