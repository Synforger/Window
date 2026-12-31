"""A row of the run held back by a row that nobody moves is found by the patrol: the tiers of both and of the project are told once after twenty minutes, it
turns red twenty minutes later with the number of the row that holds it, and it stops being so when that row moves, the line is cut or the holder puts it to
wait with a reason."""
from __future__ import annotations

from backend.deck.doors import notice_sender
from backend.tests.deck.deck_env import CLIENT_TIER, CLIENT_TIER_ID, DECK_TIER_ID, deck_env, make_do  # noqa: F401
from backend.tests.deck.holder_env import agent_tree, record_placing
from backend.tests.deck.run_look_env import (
    HELD, QUESTION, change, close, cut, later, move, pass_minutes, patrol, press, row_of, screen_row, settled, start, stop, tab_line, tab_row, told, wait,
    world,  # noqa: F401
)

KIND = "run_blocked"


def stalled(env, title: str = "The stalled row", assignee: str = DECK_TIER_ID) -> int:
    """A row that waits for something outside Deck, which nothing moves."""
    item = tab_row(env, title, assignee)
    wait(env, item, waiting_on="the other machine")
    return item


def held_by(env, other: int, title: str = "Held", assignee: str = CLIENT_TIER_ID) -> int:
    """A row the operator pressed run on that needs `other` first."""
    item = screen_row(env, title, assignee, needs=(other,))
    press(env, item)
    return item


def told_of(env, blocker: int) -> list[tuple[str, str]]:
    return sorted(told(env, KIND, blocker))


def red(env, item: int) -> tuple[bool, int | None]:
    run = row_of(env, item)["run"]
    return run["stuck"], run.get("blocker")


def two_looks(env) -> None:
    later(env)
    later(env)


def test_one_stalled_row_holding_four_is_said_once_after_twenty_minutes_and_red_after_twenty_more(world):
    blocker = stalled(world)
    middle = screen_row(world, "Middle", CLIENT_TIER_ID, needs=(blocker,))
    rows = [middle, screen_row(world, "One", CLIENT_TIER_ID, needs=(middle,)), screen_row(world, "Two", CLIENT_TIER_ID, needs=(blocker,)),
            screen_row(world, "Three", CLIENT_TIER_ID, needs=(blocker,))]
    press(world, *rows)

    later(world, 5)
    assert told_of(world, blocker) == []
    later(world, 16)

    found = told_of(world, blocker)
    assert [tab for tab, _ in found] == ["ses_client", "ses_deck"]
    for _, text in found:
        assert f"#{blocker}" in text and all(f"#{row}" in text for row in rows) and "tabs deck unlink" in text
        assert "stalled" not in text and "Middle" not in text and HELD not in text
    assert [red(world, row) for row in rows] == [(False, None)] * 4
    later(world)
    assert len(told_of(world, blocker)) == 2
    assert [red(world, row) for row in rows] == [(True, blocker)] * 4
    assert not row_of(world, rows[0])["in_hand"]


def test_the_red_goes_when_the_stalled_row_moves_and_is_said_again_when_it_stands_again(world):
    blocker = stalled(world)
    row = held_by(world, blocker)
    two_looks(world)
    assert red(world, row) == (True, blocker)

    change(world, blocker, waiting_on="another machine")

    assert red(world, row) == (False, None)
    before = len(told_of(world, blocker))
    later(world)
    assert len(told_of(world, blocker)) == before * 2


def test_a_note_of_work_on_the_held_row_does_not_clear_the_red_and_a_wait_on_the_operators_words_does(world):
    blocker = stalled(world)
    row = held_by(world, blocker)
    two_looks(world)
    pass_minutes(world)
    assert world.client.post(f"/deck/items/personal/{row}/log", json={"tab": "ses_client", "what": "looked at it"}).status_code == 200
    assert red(world, row) == (True, blocker)

    wait(world, row, waiting_on=f"#{blocker}", tab="ses_client", operator_said=True)

    assert row_of(world, row)["run"] is None
    before = len(told_of(world, blocker))
    two_looks(world)
    assert len(told_of(world, blocker)) == before


def test_a_cut_line_clears_the_red(world):
    blocker = stalled(world)
    row = screen_row(world, "Held", CLIENT_TIER_ID)
    press(world, row)
    link = tab_line(world, row, blocker, hold_reason=HELD, tab="ses_client")
    two_looks(world)
    assert red(world, row) == (True, blocker)

    cut(world, link, tab="ses_client")

    assert red(world, row) == (False, None)


def test_a_line_drawn_after_the_press_with_its_reason_is_still_looked_at(world):
    blocker = stalled(world)
    row = screen_row(world, "Held", CLIENT_TIER_ID)
    press(world, row)
    tab_line(world, row, blocker, hold_reason=HELD, tab="ses_client")

    two_looks(world)

    assert told_of(world, blocker) and red(world, row) == (True, blocker)


def test_a_row_that_waits_and_that_its_holder_never_wrote_on_is_looked_at(world):
    blocker = stalled(world)
    row = screen_row(world, "Held", CLIENT_TIER_ID, needs=(blocker,))
    wait(world, row, waiting_on=f"#{blocker}", tab="ses_client")
    press(world, row)

    two_looks(world)

    assert red(world, row) == (True, blocker)


def test_the_operators_turn_is_not_told_again(world):
    do = make_do(world, world.project)
    asked = tab_row(world, "Decide")
    assert world.client.post(f"/deck/items/personal/{asked}/ask", json={"tab": "ses_deck", **QUESTION}).status_code == 200
    rows = [held_by(world, do), held_by(world, asked, "Held too")]

    two_looks(world)

    assert told(world, KIND) == [] and [red(world, row) for row in rows] == [(False, None)] * 2


def test_nothing_is_red_while_a_row_further_down_is_worked_on(world):
    bottom = screen_row(world, "Bottom")
    press(world, bottom)
    start(world, bottom)
    world.working.add("ses_deck")
    middle = tab_row(world, "Middle")
    wait(world, middle, waiting_on=f"#{bottom}", depends=[bottom])
    row = held_by(world, middle)

    two_looks(world)

    assert told(world, KIND) == [] and red(world, row) == (False, None)
    move(world, bottom, "done", evidence="x https://example.test/proof")
    two_looks(world)
    # the middle row follows the bottom one into the run, so it is no row that nobody moves
    assert row_of(world, middle)["state"] == "todo" and row_of(world, middle)["run"] is not None
    assert told(world, KIND) == [] and red(world, row) == (False, None)


def test_a_row_left_to_be_taken_up_after_the_rows_below_it_closed_goes_into_the_run(world):
    bottom = tab_row(world, "Bottom")
    start(world, bottom)
    world.working.add("ses_deck")
    middle = tab_row(world, "Middle")
    wait(world, middle, waiting_on=f"#{bottom}", depends=[bottom])
    row = held_by(world, middle)

    move(world, bottom, "done", evidence="x https://example.test/proof")
    two_looks(world)

    assert row_of(world, middle)["run"] is not None and told_of(world, middle) == [] and red(world, row) == (False, None)


def test_a_row_in_doing_the_operator_took_out_of_the_run_holds_back_once_nobody_moves_it(world):
    blocker = tab_row(world, "Taken up")
    press(world, blocker)
    stop(world, blocker)
    start(world, blocker)
    world.working.add("ses_deck")
    row = held_by(world, blocker)
    two_looks(world)
    assert told_of(world, blocker) == []

    world.working.clear()
    two_looks(world)

    assert told_of(world, blocker) and red(world, row) == (True, blocker)


def test_a_row_in_doing_that_found_it_needs_another_first_draws_that_one_into_the_run(world):
    row = screen_row(world, "Begun", CLIENT_TIER_ID)
    press(world, row)
    start(world, row, tab="ses_client")
    world.working.add("ses_client")
    blocker = tab_row(world, "Found later", needs=())
    tab_line(world, row, blocker, tab="ses_client")

    assert row_of(world, blocker)["run"] is not None
    world.working.clear()
    two_looks(world)

    assert told(world, "run_start", blocker) and told_of(world, blocker) == [] and red(world, row) == (False, None)


def test_another_press_sends_the_word_again_at_the_next_look(world):
    blocker = stalled(world)
    row = held_by(world, blocker)
    two_looks(world)
    before = len(told_of(world, blocker))

    press(world, row)
    assert red(world, row) == (False, None)
    later(world, 10)

    assert len(told_of(world, blocker)) == before * 2


def test_only_the_tiers_of_the_two_rows_get_a_tab_of_their_own(world, monkeypatch):
    folder = agent_tree(world, monkeypatch)
    (folder / CLIENT_TIER).mkdir(parents=True)
    placed = record_placing(world, monkeypatch)
    blocker = stalled(world, assignee=CLIENT_TIER_ID)
    held_by(world, blocker)
    del world.tabs["ses_deck"], world.tabs["ses_client"]
    world.typed.clear()

    later(world)

    assert [tier for _, tier in placed] == [CLIENT_TIER]
    assert [tab for tab, _ in told_of(world, blocker)] == ["ses_placed"]


def test_a_word_that_did_not_arrive_is_dropped_once_nothing_is_held_back(world):
    blocker = stalled(world)
    row = screen_row(world, "Held", CLIENT_TIER_ID)
    press(world, row)
    link = tab_line(world, row, blocker, hold_reason=HELD, tab="ses_client")
    world.fail["ses_client"] = RuntimeError("asleep")
    world.fail["ses_deck"] = RuntimeError("asleep")
    later(world)
    world.fail.clear()
    world.typed.clear()
    cut(world, link, tab="ses_client")

    world.screen.portal.call(notice_sender.resend_owed)
    assert settled()

    assert told(world, KIND) == []
    patrol(world)


def test_a_closed_row_holds_nothing_back(world):
    blocker = stalled(world)
    row = held_by(world, blocker)
    close(world, blocker)

    two_looks(world)

    assert told(world, KIND) == [] and red(world, row)[1] is None
