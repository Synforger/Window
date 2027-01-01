"""What the watch for a stall tells, on made-up books and lists of pull requests: an expected end half a day later once for one thing, again for another
thing half a day after that and again after it came back; nothing for added work; a pull request green for an hour once; and a memory that a restart
reads back."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from backend.deck.rules import slip_watch, slip_watch_text
from backend.deck.rules.finish_time import MS_PER_HOUR, PACE
from backend.deck.store import slip_watch_store

START = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)


def _time(hours: float) -> str:
    return (START + timedelta(hours=hours)).isoformat()


def _row(number: int, hours: float, *, state: str = "todo", **extra) -> dict:
    return {"id": number, "book": "personal", "state": state, "estimate_hours": hours, "assignee": "agent_a:tiers/Deck",
            "run": {"at": _time(0), "seen": False, "stuck": False}, **extra}


class _Watch:
    """One watch over a book whose rows a test changes between its looks."""

    def __init__(self, *items: dict, lines: tuple[tuple[int, int], ...] = ()) -> None:
        self.items = {item["id"]: item for item in items}
        self.lines = list(lines)
        self.memory: slip_watch.FinishMemory | None = None
        assert self.look(0) is None

    def look(self, hours: float) -> slip_watch.Slip | None:
        links = [{"kind": "depends", "item_id": item, "other_id": other} for item, other in self.lines]
        books = [{"name": "personal", "items": list(self.items.values()), "links": links}]
        now = START + timedelta(hours=hours)
        self.memory, slip = slip_watch.look_at_finish(books, now.timestamp() * 1000, self.memory)
        return slip

    def done(self, number: int, hours: float) -> None:
        # done long before the window of the pace, so that the chain alone gives the time
        self.items[number].update(state="done", done_at=_time(hours - 100))


def _hours(slip: slip_watch.Slip) -> float:
    return (slip.to_ms - slip.from_ms) / MS_PER_HOUR


def _two_rows() -> _Watch:
    return _Watch(_row(1, 2), _row(2, 1), lines=((2, 1),))


def test_eleven_hours_later_is_not_told_and_twelve_is_told_once() -> None:
    watch = _two_rows()
    assert watch.look(11) is None
    slip = watch.look(12)
    assert (_hours(slip), slip.leading) == (12, "personal:1")
    assert watch.look(12.5) is None


def test_the_same_thing_is_not_told_again_however_far_the_end_moves() -> None:
    watch = _two_rows()
    assert watch.look(12) is not None
    assert watch.look(25) is None and watch.look(60) is None


def test_another_thing_is_told_twelve_hours_after_the_last_notice() -> None:
    watch = _two_rows()
    assert watch.look(12) is not None
    watch.done(1, 12)
    # the first row done brings the end two hours nearer, which the twelve hours start from
    assert watch.look(25) is None
    slip = watch.look(26)
    assert (slip.leading, _hours(slip)) == ("personal:2", 24)
    assert watch.look(27) is None


def test_the_time_of_a_row_added_to_running_is_no_slip() -> None:
    watch = _two_rows()
    watch.items[3] = _row(3, 30)
    watch.lines.append((3, 2))
    assert watch.look(0.1) is None
    watch.items[4] = _row(4, 100)
    assert watch.look(0.2) is None
    assert watch.memory.slip_ms < MS_PER_HOUR
    # what was added is compared with from the next look on
    assert watch.look(12.3).leading == "personal:4"


def test_an_end_that_came_back_to_the_line_is_counted_anew() -> None:
    watch = _Watch(_row(1, 40), _row(2, 1), lines=((2, 1),))
    assert watch.look(12) is not None
    watch.items[1]["estimate_hours"] = 1
    assert watch.look(12) is None
    assert (watch.memory.slip_ms, watch.memory.told) == (0, frozenset())
    assert watch.look(23) is None
    slip = watch.look(24)
    assert (slip.leading, _hours(slip)) == ("personal:1", 12)


def test_running_with_no_open_row_left_forgets_what_it_told() -> None:
    watch = _two_rows()
    assert watch.look(12) is not None
    watch.done(1, 12)
    watch.done(2, 12)
    assert watch.look(13) is None and watch.memory is None


def _stuck(watch: _Watch, number: int, is_stuck: bool = True) -> None:
    watch.items[number]["run"]["stuck"] = is_stuck


def test_a_stuck_row_at_the_head_of_a_chain_is_counted_and_told_once() -> None:
    watch = _two_rows()
    _stuck(watch, 1)
    assert watch.look(0.1) is None
    assert watch.look(11) is None
    slip = watch.look(12)
    assert (_hours(slip), slip.leading) == (12, "personal:1")
    assert watch.look(25) is None


def test_a_row_taken_up_and_stuck_does_not_use_up_its_estimate() -> None:
    watch = _Watch(_row(1, 20, state="doing", state_at=_time(0)), _row(2, 1), lines=((2, 1),))
    assert watch.look(5) is None
    _stuck(watch, 1)
    assert watch.look(5.2) is None
    assert watch.look(16.9) is None
    slip = watch.look(17.1)
    assert slip.leading == "personal:1" and 12 <= _hours(slip) < 12.2
    assert watch.look(30) is None


def test_the_look_a_row_turns_stuck_at_tells_nothing_of_the_time_it_was_worked_on() -> None:
    # fifteen of its twenty hours are gone when it is found stuck: the end must not jump by them
    watch = _Watch(_row(1, 20, state="doing", state_at=_time(0)), _row(2, 1), lines=((2, 1),))
    assert watch.look(15) is None
    _stuck(watch, 1)
    assert watch.look(15.2) is None
    assert watch.memory.slip_ms < MS_PER_HOUR
    _stuck(watch, 1, False)
    assert watch.look(15.4) is None


def test_a_row_past_its_estimate_that_turns_stuck_does_not_jump_to_now() -> None:
    watch = _Watch(_row(1, 1, state="doing", state_at=_time(0)))
    assert watch.look(8) is None
    _stuck(watch, 1)
    assert watch.look(8.2) is None
    assert watch.look(12.9) is None
    assert watch.look(13.1).leading == "personal:1"


def test_rows_that_come_back_after_waiting_for_the_operator_are_no_slip() -> None:
    watch = _two_rows()
    watch.items[1]["waiting_on"] = "operator"
    assert watch.look(1) is None
    assert watch.look(20) is None
    del watch.items[1]["waiting_on"]
    assert watch.look(20.2) is None
    # they are compared with from the next look on
    assert watch.look(32.2).leading == "personal:1"


def test_a_row_that_leaves_to_wait_for_the_operator_is_no_return_to_the_line() -> None:
    watch = _Watch(_row(1, 40), _row(2, 1))
    assert watch.look(12).leading == "personal:1"
    watch.items[1]["waiting_on"] = "operator"
    # the end comes back from hour 52 to hour 13 with the row, which is compared in neither look
    assert watch.look(12.1) is None
    del watch.items[1]["waiting_on"]
    assert watch.look(12.3) is None
    assert watch.look(25.5) is None
    assert watch.memory.told == {"personal:1"} and watch.memory.slip_ms >= 24 * MS_PER_HOUR


def test_a_new_stall_after_a_done_row_brought_the_end_back_is_told() -> None:
    watch = _Watch(_row(1, 40), _row(2, 1))
    assert watch.look(12).leading == "personal:1"
    watch.done(1, 12.1)
    assert watch.look(12.1) is None
    assert (watch.memory.slip_ms, watch.memory.told) == (0, frozenset())
    assert watch.look(23.9) is None
    assert watch.look(24.2).leading == "personal:2"


def _until(watch: _Watch, number: int, hours: float) -> None:
    watch.items[number].update(state="waiting", wait_until=_time(hours))


def test_a_counted_row_put_off_for_two_days_is_no_slip() -> None:
    watch = _Watch(_row(1, 2), _row(2, 1), _row(3, 1), lines=((2, 1),))
    assert watch.look(1) is None
    _until(watch, 1, 49)
    assert watch.look(1.1) is None
    assert watch.look(1.3) is None


def test_a_time_moved_a_day_further_is_no_slip() -> None:
    watch = _Watch(_row(1, 2), _row(2, 1), _row(3, 1), lines=((2, 1),))
    _until(watch, 1, 24)
    assert watch.look(1) is None
    _until(watch, 1, 48)
    assert watch.look(1.1) is None
    assert watch.look(1.3) is None


def test_a_row_that_does_not_move_for_twelve_hours_after_its_time_has_come_is_told() -> None:
    watch = _Watch(_row(1, 2), _row(2, 1), lines=((2, 1),))
    _until(watch, 1, 24)
    assert watch.look(1) is None
    assert watch.look(23) is None
    # counted again from the first look after its time
    assert watch.look(24.1) is None
    assert watch.look(36) is None
    assert watch.look(36.2).leading == "personal:1"


def test_a_slip_by_pace_is_named_by_the_pace() -> None:
    watch = _Watch(_row(1, 1), _row(2, 1))
    watch.items[9] = _row(9, 1, state="done", done_at=_time(19.9))
    watch.items[9]["run"]["at"] = _time(0)
    watch.items[1]["estimate_hours"] = 0.1
    assert watch.look(20).leading == PACE


def test_the_words_name_the_row_and_the_command_and_no_title() -> None:
    watch = _two_rows()
    watch.items[1]["title"] = "a title that is not said"
    words = slip_watch_text.slip_words(watch.look(12))
    assert "#1 (帳面 personal)" in words and "`tabs deck show 1 --book personal`" in words and "12 時間" in words
    assert "a title" not in words


def test_a_memory_read_back_tells_nothing_twice(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(slip_watch_store, "DECK_SLIP_WATCH_PATH", tmp_path / "watch.json")
    watch = _two_rows()
    assert watch.look(12) is not None
    slip_watch_store.save(slip_watch_store.Kept(watch.memory, (("repo", 1),)))
    kept = slip_watch_store.load()
    assert (kept.finish, kept.pulls) == (watch.memory, (("repo", 1),))
    watch.memory = kept.finish
    assert watch.look(13) is None


def test_a_memory_that_is_missing_or_broken_is_a_first_look(tmp_path, monkeypatch) -> None:
    path = tmp_path / "watch.json"
    monkeypatch.setattr(slip_watch_store, "DECK_SLIP_WATCH_PATH", path)
    assert slip_watch_store.load() == slip_watch_store.Kept()
    for broken in ("{", "[]", '{"finish": {}, "pulls": []}'):
        path.write_text(broken)
        assert slip_watch_store.load() == slip_watch_store.Kept()


def _pull(number: int, minutes_ago: float) -> dict:
    return {"repo": "client", "number": number, "url": f"https://example.test/pull/{number}",
            "green_since": (START - timedelta(minutes=minutes_ago)).isoformat()}


def _due(told, *listed: dict) -> tuple[list, list[int]]:
    pulls = slip_watch.parse_pulls(json.dumps(list(listed)))
    kept, due = slip_watch.look_at_pulls(pulls, START, told)
    return kept, [pull.number for pull in due]


def test_a_pull_request_is_told_after_an_hour_of_green_and_only_once() -> None:
    assert _due([], _pull(1, 59)) == ([], [])
    kept, due = _due([], _pull(1, 60))
    assert due == [1]
    assert _due(kept, _pull(1, 70))[1] == []


def test_two_pull_requests_due_at_once_are_told_together_and_one_no_longer_listed_is_forgotten() -> None:
    kept, due = _due([], _pull(1, 90), _pull(2, 61), _pull(1, 90))
    assert due == [1, 2]
    words = slip_watch_text.pulls_words(slip_watch.parse_pulls(json.dumps([_pull(1, 90), _pull(2, 61)])), START)
    assert "2 本" in words and "client #1" in words and "https://example.test/pull/2" in words
    assert _due(kept, _pull(2, 61))[0] == [("client", 2)]


def test_an_output_of_another_shape_says_nothing() -> None:
    for printed in ("", "{}", "[1]", '[{"repo": "client"}]'):
        assert slip_watch.parse_pulls(printed) is None
    for wrong in ({"number": "1"}, {"number": True}, {"repo": "two\nlines"}, {"url": "file:///etc/hosts"}, {"url": "https://a b"},
                  {"green_since": "yesterday"}, {"green_since": 5}):
        assert slip_watch.parse_pulls(json.dumps([{**_pull(1, 90), **wrong}])) is None
