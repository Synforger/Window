"""The expected end of "Running" worked out by the backend: the same as the screen's on the table of cases both read, and what the time hangs on."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.deck.rules.finish_time import MS_PER_HOUR, PACE, read_running, time_ms

TABLE = json.loads((Path(__file__).parents[3] / "frontend/tests/features/deck/run/finishTimeCases.json").read_text(encoding="utf-8"))
NOW = time_ms(TABLE["now"])


def _read(books) -> dict | None:
    finish = read_running(books, NOW).finish
    if finish is None:
        return None
    hours = None if finish.at_ms is None else (finish.at_ms - NOW) / MS_PER_HOUR
    return {"hours": hours, "leftOut": finish.left_out, "unestimated": finish.unestimated}


@pytest.mark.parametrize("case", TABLE["cases"], ids=lambda case: case["name"])
def test_the_backend_reads_the_table_the_screen_reads_the_same_way(case) -> None:
    assert _read(case["books"]) == case["expect"]


def _row(number: int, hours: float, *, state: str = "todo", **extra) -> dict:
    return {"id": number, "book": "personal", "state": state, "estimate_hours": hours, "assignee": "agent_a:tiers/Deck",
            "run": {"at": TABLE["now"], "seen": False, "stuck": False}, **extra}


def _leading(items: list[dict], lines: list[tuple[int, int]]) -> str | None:
    links = [{"kind": "depends", "item_id": item, "other_id": other} for item, other in lines]
    return read_running([{"name": "personal", "items": items, "links": links}], NOW).finish.leading


def test_the_time_hangs_on_the_first_row_of_the_longest_chain_that_nobody_works_on() -> None:
    items = [_row(1, 2, state="doing", state_at=TABLE["now"]), _row(2, 1), _row(3, 1), _row(4, 3)]
    assert _leading(items, [(2, 1), (3, 2)]) == "personal:2"


def test_a_chain_that_is_all_being_worked_on_hangs_on_its_first_row() -> None:
    items = [_row(1, 2, state="doing", state_at=TABLE["now"]), _row(2, 2, state="doing", state_at=TABLE["now"])]
    assert _leading(items, [(2, 1)]) == "personal:1"


def test_a_row_held_by_its_own_time_for_longer_than_what_it_needs_begins_the_chain() -> None:
    items = [_row(1, 1), _row(2, 1, state="waiting", wait_until="2026-12-12T18:00:00+09:00")]
    assert _leading(items, [(2, 1)]) == "personal:2"


def test_the_pace_is_named_when_it_is_the_later_reading() -> None:
    done = _row(9, 1, state="done", done_at=TABLE["now"])
    done["run"]["at"] = "2026-12-12T09:00:00+09:00"
    early = [_row(1, 1), _row(2, 1)]
    for item in early:
        item["run"]["at"] = "2026-12-12T09:00:00+09:00"
    assert _leading([*early, done], []) == PACE
