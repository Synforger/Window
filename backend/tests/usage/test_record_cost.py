"""Which answers of the conversation records are counted within spans of time (`record_cost.answers_within`)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.usage import record_cost

T0 = datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc)
PRICES = {"models": {"model-x": {"input": 2.0, "output": 10.0, "cache_read": 0.1}}}


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def record(folder: Path, name: str, answers: list[tuple[str, int]]) -> Path:
    """A record with an answer of the id and minute of each of `answers`, a line each in this order."""
    path = folder / f"{name}.jsonl"
    path.write_text("".join(json.dumps({"type": "assistant", "timestamp": at(minute).isoformat(),
                                        "message": {"id": key, "model": "model-x", "usage": {"output_tokens": 1}}}) + "\n"
                            for key, minute in answers))
    return path


def found(records: list[Path], *spans: tuple[int, int]) -> list[tuple[str, object, datetime]]:
    read = record_cost.answers_within(records, [(at(start), at(end)) for start, end in spans], PRICES)
    return [(path.stem, answer.id, answer.at) for path, answer in read]


def test_a_span_takes_the_answer_at_its_start_and_leaves_the_one_at_its_end(tmp_path) -> None:
    one = record(tmp_path, "one", [("before", 9), ("first", 10), ("last", 19), ("after", 20)])
    assert found([one], (10, 20)) == [("one", "first", at(10)), ("one", "last", at(19))]
    assert found([one], (10, 10)) == []


def test_spans_that_overlap_give_each_answer_once_in_the_order_of_the_lines(tmp_path) -> None:
    one = record(tmp_path, "one", [("late", 30), ("early", 10), ("middle", 20), ("outside", 50)])
    assert found([one], (15, 40), (5, 25)) == [("one", "late", at(30)), ("one", "early", at(10)), ("one", "middle", at(20))]


def test_an_answer_two_records_hold_is_taken_from_the_first_line_within_the_spans_of_the_first_record_given(tmp_path) -> None:
    one = record(tmp_path, "one", [("outside-here", 50), ("both", 15), ("both", 12)])
    two = record(tmp_path, "two", [("outside-here", 11), ("both", 11), ("own", 13)])
    assert found([one, two], (10, 20)) == [("one", "both", at(15)), ("two", "outside-here", at(11)), ("two", "own", at(13))]
    assert found([two, one], (10, 20)) == [("two", "outside-here", at(11)), ("two", "both", at(11)), ("two", "own", at(13))]
