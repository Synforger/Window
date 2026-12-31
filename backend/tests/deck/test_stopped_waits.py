"""A wait the operator holds (put there by their own hand on the screen, or by a tab on their words) is not taken off when what it needs is closed: no tab is
told to start the row, by the closing write or by the patrol, until they press run or a tab moves it on their words."""
from __future__ import annotations

import pytest

from backend.tests.deck.deck_env import CLIENT_TIER_ID, deck_env  # noqa: F401
from backend.tests.deck.run_look_env import (
    HELD, NEXT_CHECK, close, later, move, pass_minutes, patrol, press, row_of, screen_row, settled, tab_row, told, wait, waited_while_running, world,  # noqa: F401
)

START = "始めてください"
NOT_A_START = "始める合図ではありません"


def change(env, row: int, **body) -> None:
    """The tab writes what the row waits for anew: `tabs deck set`."""
    pass_minutes(env)
    operator_said = body.pop("operator_said", False)
    answer = env.client.patch(f"/deck/items/personal/{row}", json={"tab": "ses_deck", "changes": body, "operator_said": operator_said})
    assert answer.status_code == 200, answer.json()
    assert settled()


def stop_by_words(env, row: int) -> None:
    """The tab puts the row to wait because the operator told it to: no word of what it waits for."""
    wait(env, row, operator_said=True, no_row="操作者が止めた")


def stop_on_screen(env, row: int) -> None:
    pass_minutes(env)
    answer = env.screen.post(f"/deck/operator/items/personal/{row}/state", json={"to": "waiting"})
    assert answer.status_code == 200, answer.json()
    assert settled()


def starts(env, row: int) -> list[str]:
    return [text for _, text in env.typed if START in text and f"#{row}" in text.replace(f'item="{row}"', f"#{row}")]


def held_behind(env, *, pressed: bool) -> tuple[int, int]:
    """A row the operator asked for that needs an open one first, in the run when `pressed`. → (the front, the row)."""
    front = tab_row(env, "Front")
    row = screen_row(env, "Behind", CLIENT_TIER_ID, needs=(front,))
    if pressed:
        press(env, row)
    return front, row


def waits_untold(env, row: int) -> bool:
    found = row_of(env, row)
    return found["state"] == "waiting" and starts(env, row) == [] and not told(env, "run_start") and not told(env, "run_nudge")


@pytest.mark.parametrize("pressed", [False, True])
@pytest.mark.parametrize("stop", [stop_by_words, stop_on_screen])
def test_a_wait_the_operator_holds_stays_when_what_it_needs_is_closed(world, stop, pressed):
    front, row = held_behind(world, pressed=pressed)
    stop(world, row)

    close(world, front)
    patrol(world)
    later(world)
    later(world)

    # a tab that stops a row of the run on the operator's words takes it out of the run; the screen's own move leaves it in
    assert waits_untold(world, row) and (row_of(world, row)["run"] is None) is (not pressed or stop is stop_by_words)
    (_, text), = told(world, "unblocked", row)
    assert NOT_A_START in text


def test_a_row_that_waits_already_is_held_once_its_wait_is_written_on_the_operators_words(world):
    front, row = held_behind(world, pressed=True)
    waited_while_running(world, row, waiting_on=f"#{front}")
    change(world, row, operator_said=True, wait_condition="操作者が止めた")

    close(world, front)
    patrol(world)

    assert waits_untold(world, row)


def test_a_wait_nobody_held_by_their_words_is_taken_off(world):
    front, row = held_behind(world, pressed=False)
    wait(world, row, no_row="nothing to point at")

    close(world, front)

    assert row_of(world, row)["state"] == "todo" and len(starts(world, row)) == 1


@pytest.mark.parametrize("pressed", [False, True])
def test_the_operators_press_lifts_the_hold(world, pressed):
    front, row = held_behind(world, pressed=pressed)
    stop_by_words(world, row)
    assert row_of(world, row)["in_hand"] is False

    press(world, row)
    close(world, front)

    assert row_of(world, row)["state"] == "todo" and row_of(world, row)["run"] is not None and len(starts(world, row)) == 1


def test_a_tab_puts_a_held_row_into_the_run_only_on_the_operators_words(world):
    front, row = held_behind(world, pressed=False)
    stop_by_words(world, row)
    close(world, front)

    def add(**words) -> dict:
        pass_minutes(world)
        answer = world.client.post("/deck/items/personal/run", json={"tab": "ses_client", "items": [row], **words}).json()
        assert settled()
        return answer

    assert add()["refused"] == [{"item": row, "code": "run_stopped_by_operator"}]
    patrol(world)
    assert starts(world, row) == []
    assert add(operator_said=True)["started"] == [row]
    patrol(world)
    assert row_of(world, row)["state"] == "todo"


def test_a_tab_that_moves_a_held_row_on_the_operators_words_ends_the_hold(world):
    front, row = held_behind(world, pressed=False)
    stop_by_words(world, row)
    move(world, row, "todo", tab="ses_client", operator_said=True)
    move(world, row, "waiting", tab="ses_client", next_check=NEXT_CHECK, hold_reason=HELD, no_row="nothing to point at")

    close(world, front)

    assert row_of(world, row)["state"] == "todo" and len(starts(world, row)) == 1


def test_a_held_row_of_the_run_is_not_asked_to_go_round_what_it_needs(world):
    front, row = held_behind(world, pressed=True)
    stop_on_screen(world, row)

    later(world)
    later(world)

    assert told(world, "run_blocked", front) == [] and row_of(world, row)["run"]["blocker"] is None
