"""The records kept between counts: each line is read once, and what a count gets is what reading the whole record gives."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.deck.doors import kept_records
from backend.deck.doors.kept_records import KeptRecords, Record
from backend.usage import record_cost

PRICES = {"models": {"claude-test-1": {"input": 1.0, "output": 2.0, "cache_read": 0.1, "cache_write_5m": 1.25, "cache_write_1h": 2.0}}}


def line(number: int, **message) -> str:
    return json.dumps({"type": "assistant", "timestamp": f"2027-01-02T00:{number:02d}:00Z", "session_id": "s",
                       "message": {"id": f"m{number}", "model": "claude-test-1", "usage": {"input_tokens": 1000 * number}, **message}}) + "\n"


@pytest.fixture
def parsed(monkeypatch) -> list[str]:
    """The ids of the answers that were read out of a record, in order."""
    found: list[str] = []
    real = record_cost.answer_of_row

    def spy(row: dict, prices: dict) -> record_cost.Answer | None:
        found.append(row["message"]["id"])
        return real(row, prices)

    monkeypatch.setattr(record_cost, "answer_of_row", spy)
    return found


def whole(path: Path) -> Record:
    return KeptRecords().load(path, PRICES)


def ids(record: Record) -> list[object]:
    return [message_id for message_id, _session, _at in record.timed]


def test_a_later_count_reads_only_the_lines_added_and_finds_what_a_whole_reading_finds(tmp_path, parsed) -> None:
    path, records = tmp_path / "a.jsonl", KeptRecords()
    path.write_text(line(1) + '{"type": "user"}\n' + line(2), encoding="utf-8")
    first = records.load(path, PRICES)
    assert ids(first) == ["m1", "m2"] and records.load(path, PRICES) is first
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line(3) + "not json\n")
    later = records.load(path, PRICES)
    assert parsed == ["m1", "m2", "m3"]
    assert ids(later) == ["m1", "m2", "m3"] and later == whole(path)


def test_a_line_still_being_written_waits_for_its_end(tmp_path) -> None:
    path, records = tmp_path / "a.jsonl", KeptRecords()
    path.write_text(line(1) + line(2)[:40], encoding="utf-8")
    assert ids(records.load(path, PRICES)) == ["m1"]
    path.write_text(line(1) + line(2), encoding="utf-8")
    assert ids(records.load(path, PRICES)) == ["m1", "m2"]


def test_a_record_cut_short_or_replaced_is_read_anew(tmp_path) -> None:
    path, records = tmp_path / "a.jsonl", KeptRecords()
    path.write_text(line(1) + line(2), encoding="utf-8")
    records.load(path, PRICES)
    path.write_text(line(3), encoding="utf-8")
    assert ids(records.load(path, PRICES)) == ["m3"]
    other = tmp_path / "b.jsonl"
    other.write_text(line(4) + line(5), encoding="utf-8")
    other.replace(path)
    assert ids(records.load(path, PRICES)) == ["m4", "m5"]


def test_another_table_of_prices_prices_every_answer_again(tmp_path, parsed) -> None:
    path, records = tmp_path / "a.jsonl", KeptRecords()
    path.write_text(line(1), encoding="utf-8")
    records.load(path, PRICES)
    records.load(path, json.loads(json.dumps(PRICES)))
    assert parsed == ["m1"]
    records.load(path, {"models": {}})
    assert parsed == ["m1", "m1"]


def test_a_record_that_cannot_be_read_holds_nothing_until_it_can(tmp_path) -> None:
    path, records = tmp_path / "a.jsonl", KeptRecords()
    assert records.load(path, PRICES) == Record(record_cost.by_time([]), ())
    path.write_text(line(1), encoding="utf-8")
    assert ids(records.load(path, PRICES)) == ["m1"]


def test_a_record_not_asked_for_in_a_day_is_forgotten(tmp_path, parsed, monkeypatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(kept_records.time, "monotonic", lambda: clock[0])
    idle, asked, records = tmp_path / "a.jsonl", tmp_path / "b.jsonl", KeptRecords()
    idle.write_text(line(1), encoding="utf-8")
    asked.write_text(line(2), encoding="utf-8")
    records.load(idle, PRICES)
    clock[0] += kept_records.FORGET_AFTER_SEC - 1
    records.load(asked, PRICES)
    clock[0] += 2
    records.load(asked, PRICES)
    records.load(idle, PRICES)
    assert parsed == ["m1", "m2", "m1"]
