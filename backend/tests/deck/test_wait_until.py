"""A row may wait for a time, or for the holder's usage window to come back, and then starts by itself: the first look after the time takes the wait off, puts
the row into the run and tells its holder once. Until then it is neither red nor told of. A tab may name a time only for a row the run takes."""
from __future__ import annotations

from datetime import timedelta

import pytest

import backend._common.config as config_mod
from backend.deck.rules.dates import format_time
from backend.deck.store.deck_database import utc_now
from backend.tests.deck.deck_env import CLIENT_TIER_ID, deck_env  # noqa: F401
from backend.tests.deck.run_look_env import (  # noqa: F401
    HELD, later, pass_minutes, patrol, press, row_of, screen_row, settled, stop, tab_row, told, wait, world,
)

USAGE = "backend.deck.doors.until_door.read_all_rate_limits_tail"


def at(minutes: int) -> str:
    """The time `minutes` from now as a tab writes it."""
    return (utc_now() + timedelta(minutes=minutes)).replace(microsecond=0).isoformat()


def wait_until(env, item: int, until: str, **body):
    pass_minutes(env)
    answer = env.client.post(f"/deck/items/personal/{item}/state", json={"tab": "ses_deck", "to": "waiting", "until": until, "hold_reason": HELD, **body})
    assert settled()
    return answer


def codes(answer) -> list[str]:
    assert answer.status_code != 200, answer.json()
    return answer.json()["detail"]["params"]["codes"]


def in_run(env, title: str = "Row") -> int:
    item = screen_row(env, title)
    press(env, item)
    env.typed.clear()
    return item


def starts(env, item: int) -> int:
    """How many words to start the row reached a tab."""
    return sum(f"#{item}" in text for _, text in told(env, "run_start"))


def test_a_row_of_the_run_waits_for_its_time_unnudged_and_then_starts_and_is_told_once(world):
    item = in_run(world)
    due = at(180)

    assert wait_until(world, item, due).status_code == 200

    for _ in range(3):
        later(world, 40)
    row = row_of(world, item)
    assert (row["state"], row["wait_until"], row["run"]["stuck"], row["next_check"]) == ("waiting", format_time(utc_now().fromisoformat(due)), False, None)
    assert world.typed == []

    later(world, 70)
    later(world, 1)

    row = row_of(world, item)
    assert (row["state"], row["wait_until"], starts(world, item)) == ("todo", None, 1)
    assert row["run"] is not None


def test_a_row_waiting_for_a_time_days_off_carries_no_mark_of_a_wait_gone_quiet(world):
    item = in_run(world)
    assert wait_until(world, item, at(60 * 24 * 8)).status_code == 200

    pass_minutes(world, 60 * 24 * 6)

    assert "wait_stale" not in row_of(world, item)["marks"]


def test_a_row_given_on_the_screen_goes_into_the_run_at_its_time(world):
    item = screen_row(world, "Given")
    assert wait_until(world, item, at(30)).status_code == 200
    assert row_of(world, item)["run"] is None

    later(world, 40)

    row = row_of(world, item)
    assert (row["state"], row["started_by"]["kind"], starts(world, item)) == ("todo", "given", 1)


def test_a_time_is_refused_for_a_row_nothing_of_the_operators_puts_into_the_run(world, monkeypatch):
    monkeypatch.setattr("backend.routes.deck.operator_quote_is_said", lambda tab_id, quote: True)
    item = tab_row(world, "Own idea")

    assert codes(wait_until(world, item, at(30))) == ["run_needs_operator_words"]
    assert codes(wait_until(world, item, at(30), operator_quote="どうしてこうなってしまうのか")) == ["run_needs_operator_words"]
    later(world, 40)
    assert (row_of(world, item)["state"], row_of(world, item)["wait_until"]) == ("todo", None)

    # the clock of the book stands 40 minutes ahead by now
    assert wait_until(world, item, at(120), operator_quote="30 分したら始めて").status_code == 200
    later(world, 90)

    row = row_of(world, item)
    assert (row["state"], row["started_by"]["kind"], row["started_by"]["words"]) == ("todo", "talk", "30 分したら始めて")


def test_a_row_that_waits_already_takes_a_time(world):
    item = screen_row(world, "Held back")
    wait(world, item, waiting_on="a supplier")

    assert wait_until(world, item, at(30)).status_code == 200
    later(world, 40)

    assert (row_of(world, item)["state"], row_of(world, item)["waiting_on"]) == ("todo", None)


def test_the_stop_button_and_a_hold_on_the_operators_words_take_the_time_away(world):
    stopped, held = in_run(world, "Stopped"), in_run(world, "Held")
    for item in (stopped, held):
        assert wait_until(world, item, at(30)).status_code == 200

    stop(world, stopped)
    pass_minutes(world)
    answer = world.client.patch(f"/deck/items/personal/{held}", json={"tab": "ses_deck", "operator_said": True, "changes": {"wait_condition": "not yet"}})
    assert answer.status_code == 200, answer.json()
    world.typed.clear()
    later(world, 40)

    for item in (stopped, held):
        row = row_of(world, item)
        assert (row["state"], row["wait_until"], row["run"], starts(world, item)) == ("waiting", None, None, 0)


def test_a_row_taken_out_of_its_wait_loses_its_time(world):
    item = in_run(world)
    assert wait_until(world, item, at(30)).status_code == 200

    pass_minutes(world)
    assert world.client.post(f"/deck/items/personal/{item}/state", json={"tab": "ses_deck", "to": "todo"}).status_code == 200

    assert (row_of(world, item)["state"], row_of(world, item)["wait_until"]) == ("todo", None)


def test_a_press_before_the_time_starts_the_row_now(world):
    item = in_run(world)
    assert wait_until(world, item, at(600)).status_code == 200
    assert row_of(world, item)["in_hand"] is False

    press(world, item)

    assert (row_of(world, item)["state"], row_of(world, item)["wait_until"]) == ("todo", None)


def test_the_close_of_what_it_needs_leaves_the_time_to_start_it(world):
    front = in_run(world, "Front")
    item = screen_row(world, "Behind", needs=(front,))
    assert wait_until(world, item, at(600)).status_code == 200

    pass_minutes(world)
    assert world.screen.post(f"/deck/operator/items/personal/{front}/state", json={"to": "cancelled", "reason": "not needed"}).status_code == 200
    patrol(world)

    assert row_of(world, item)["state"] == "waiting"


@pytest.mark.parametrize("words, code", [("tomorrow", "invalid_value:until"), ("2099-12-01T09:00:00", "invalid_value:until"),
                                         ("2000-01-01T09:00:00+09:00", "until_passed")])
def test_words_that_are_no_time_to_come_are_refused(world, words, code):
    assert codes(wait_until(world, screen_row(world, "Given"), words)) == [code]


def test_a_time_goes_with_a_move_to_waiting_and_is_written_by_no_other_word(world):
    item = screen_row(world, "Given")

    assert codes(wait_until(world, item, at(30), to="todo")) == ["until_only_when_waiting"]
    assert codes(wait_until(world, item, at(30), waiting_on="operator")) == ["until_waits_for_operator"]
    assert codes(world.client.patch(f"/deck/items/personal/{item}", json={"tab": "ses_deck", "changes": {"wait_until": at(30)}})) == ["field_not_editable:wait_until"]


def test_the_window_is_the_one_nearer_its_limit_and_a_reset_that_moved_on_is_waited_for_again(world, monkeypatch):
    now = utc_now().timestamp()
    reading = {"account_id": config_mod.default_account_id(), "five_hour_pct": 96, "five_hour_resets_at": now + 3600,
               "seven_day_pct": 40, "seven_day_resets_at": now + 86400}
    rows: list[dict] = []
    monkeypatch.setattr(USAGE, lambda: rows)
    item = in_run(world)

    assert codes(wait_until(world, item, "window")) == ["until_window_unread"]
    rows.append(reading)
    assert wait_until(world, item, "window").status_code == 200
    first = row_of(world, item)["wait_until"]
    assert abs(utc_now().fromisoformat(first).timestamp() - (now + 3600)) < 2

    rows.append({**reading, "five_hour_pct": 100, "five_hour_resets_at": now + 7200})
    later(world, 70)

    row = row_of(world, item)
    assert row["state"] == "waiting" and row["wait_until"] > first and starts(world, item) == 0

    rows.append({**reading, "five_hour_pct": 3, "five_hour_resets_at": now + 30000})
    later(world, 60)

    assert (row_of(world, item)["state"], starts(world, item)) == ("todo", 1)


def test_the_holder_of_another_tier_is_told_at_the_time(world):
    item = screen_row(world, "Theirs", CLIENT_TIER_ID)
    pass_minutes(world)
    answer = world.client.post(f"/deck/items/personal/{item}/state", json={"tab": "ses_client", "to": "waiting", "until": at(30), "hold_reason": HELD})
    assert answer.status_code == 200, answer.json()

    later(world, 40)

    assert [tab for tab, text in told(world, "run_start") if f"#{item}" in text] == ["ses_client"]


def test_a_row_that_waits_for_one_that_starts_at_a_time_is_neither_red_nor_told_of(world):
    first = screen_row(world, "Count on the other machine")
    held = screen_row(world, "Put it in", needs=(first,))
    press(world, first, held)
    assert wait_until(world, first, at(60 * 24)).status_code == 200

    for _ in range(3):
        later(world)

    run = row_of(world, held)["run"]
    assert (run["stuck"], run["blocker"]) == (False, None)
    assert told(world, "run_blocked") == []
