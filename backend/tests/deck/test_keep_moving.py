"""A row of the run that stopped is told to its holder until it moves: the marks a single write left run out, a row a busy tab leaves unwritten is named,
a row needed first goes into the run, the clock of telling starts when the word arrived, and a tab cannot stop a row of the run without the operator's words.
A book with nothing stopped, a row the operator stopped and the row of a tab that cannot answer are told nothing."""
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.deck.doors import notice_sender, open_books, run_door
from backend.deck.rules import run_state
from backend.deck.service import run_service
from backend.deck.store import event_log, item_rows
from backend.deck.store.book_declarations import read_declarations
from backend.deck.vocabulary import EventKind, State, WriterKind
from backend.deck.writer import Writer
from backend.tab_stop import stop_reason
from backend.tests.deck.deck_env import CLIENT_TIER_ID, DECK_TIER_ID, add_child_tab, deck_env  # noqa: F401
from backend.tests.deck.held_env import hold  # noqa: F401
from backend.tests.deck.run_look_env import (
    HELD, NEXT_CHECK, QUESTION, later, move, pass_minutes, press, record_of, row_of, screen_row, settled, start, stop, tab_row, told,
    waited_while_running, world,  # noqa: F401
)

NOT_READY = HTTPException(409, detail={"code": "agent_message_receiver_not_ready", "message": "nothing typed"})
CANNOT_WAIT = "run_row_cannot_wait"


def names(text: str, item: int) -> bool:
    return re.search(rf"#{item}(?!\d)", text) is not None


def said(env, kind: str, item: int) -> int:
    """How many messages of `kind` named the row `item`."""
    return sum(1 for _tab, text in told(env, kind) if names(text, item))


def nudges(env, item: int) -> int:
    return said(env, "run_nudge", item)


def messages(env, item: int) -> int:
    """How many messages of the run named the row, a blocked one counting by the row in the way too."""
    return sum(1 for kind in ("run_start", "run_nudge", "run_blocked", "unblocked") for _tab, text in told(env, kind)
               if names(text, item) or f'item="{item}"' in text)


def marks(env, item: int) -> list[str]:
    return [line["payload"]["run"] for line in record_of(env, item) if "run" in line["payload"]]


def over_a_day(env) -> None:
    """The looks of the patrol over 24 hours."""
    for _ in range(48):
        later(env, 30)


def log(env, item: int, tab: str = "ses_deck") -> None:
    pass_minutes(env)
    assert env.client.post(f"/deck/items/personal/{item}/log", json={"tab": tab, "what": "looked at it"}).status_code == 200


def pressed_row(env, title: str, assignee: str = DECK_TIER_ID, needs: tuple[int, ...] = ()) -> int:
    item = screen_row(env, title, assignee, needs)
    press(env, item)
    return item


def post_state(env, item: int, to: str, tab: str = "ses_deck", **fields):
    pass_minutes(env)
    return env.client.post(f"/deck/items/personal/{item}/state", json={"tab": tab, "to": to, **fields})


def codes_of(answer) -> list[str]:
    return (answer.json().get("detail") or {}).get("params", {}).get("codes", [])


def limited(env, monkeypatch, *tab_ids: str) -> set[str]:
    """The tabs stand at a usage limit; the set is the one to change."""
    stopped = set(tab_ids)
    facts = SimpleNamespace(limit_stop=SimpleNamespace(at=0.0), blocked_stop=None)
    monkeypatch.setattr(stop_reason, "facts_of_tab", lambda meta: facts if meta.id in stopped else None)
    return stopped


# --- the scenes in which nobody was told ---

def test_a_row_of_the_run_put_to_wait_is_told_again_a_day_later(world):
    row = pressed_row(world, "Waits")
    waited_while_running(world, row)
    later(world, 23 * 60)
    assert nudges(world, row) == 0

    later(world, 61)

    assert nudges(world, row) == 1


def test_a_row_written_on_once_after_being_told_again_is_told_once_more_when_it_stops(world):
    row = pressed_row(world, "Stops again")
    later(world)
    assert nudges(world, row) == 1
    log(world, row)
    later(world, 23 * 60)
    assert nudges(world, row) == 1

    later(world, 61)

    assert nudges(world, row) == 2


def test_the_telling_goes_on_after_the_row_is_red_at_growing_intervals(world):
    row = pressed_row(world, "Never taken up")
    later(world)
    later(world)
    assert nudges(world, row) == 1 and row_of(world, row)["run"]["stuck"]

    later(world, 40)
    assert nudges(world, row) == 2 and row_of(world, row)["run"]["stuck"]
    later(world, 60)
    later(world, 100)
    assert nudges(world, row) == 2
    later(world, 21)
    assert nudges(world, row) == 3
    later(world, 181)
    assert nudges(world, row) == 4


def test_a_row_a_busy_tab_leaves_unwritten_is_named_after_two_hours_and_then_every_three(world):
    worked, left = pressed_row(world, "In hand"), pressed_row(world, "Left behind")
    start(world, worked)
    start(world, left)
    world.working.add("ses_deck")
    later(world, 60)
    log(world, worked)
    assert nudges(world, left) == 0

    later(world, 61)

    assert (nudges(world, left), nudges(world, worked)) == (1, 0)
    log(world, worked)
    later(world, 90)
    log(world, worked)
    later(world, 60)
    assert nudges(world, left) == 1
    later(world, 31)
    assert nudges(world, left) == 2 and nudges(world, worked) == 0


def test_a_busy_tab_is_not_told_of_a_row_a_child_of_it_works_on(world):
    by_name, by_time = pressed_row(world, "Named to a child"), pressed_row(world, "Taken up last")
    start(world, by_name)
    start(world, by_time)
    add_child_tab(world, "ses_named")
    world.tabs["ses_named"].deck_rows = [f"personal#{by_name}"]
    add_child_tab(world, "ses_plain")
    world.tabs["ses_plain"].created_at = 4_102_444_800.0
    world.working.update({"ses_deck", "ses_named", "ses_plain"})

    later(world, 150)

    assert (nudges(world, by_name), nudges(world, by_time)) == (0, 0)


def test_a_row_needed_first_by_a_row_of_the_run_goes_into_it_and_is_told(world):
    needed = tab_row(world, "Needed")
    pressed_row(world, "After", CLIENT_TIER_ID, needs=(needed,))

    later(world, 1)

    assert said(world, "run_start", needed) == 1 and row_of(world, needed)["run"] is not None


def test_no_telling_again_and_no_red_while_the_word_to_start_has_not_arrived(world):
    world.fail["ses_deck"] = NOT_READY
    row = pressed_row(world, "Not arrived")
    later(world)
    later(world)
    later(world, 180)
    assert not {"nudged", "stuck"} & set(marks(world, row)) and not row_of(world, row)["run"]["stuck"]

    del world.fail["ses_deck"]
    world.screen.portal.call(notice_sender.resend_owed)
    assert settled()
    later(world, 1)
    later(world, 17)
    assert messages(world, row) == 1
    later(world, 3)
    assert messages(world, row) == 2 and nudges(world, row) == 1


# --- the answers to the child's questions ---

@pytest.mark.parametrize("to, fields", [("waiting", {"waiting_on": "a supplier", "next_check": NEXT_CHECK, "hold_reason": HELD}),
                                        ("someday", {"hold_reason": HELD})])
def test_a_tab_cannot_stop_a_row_of_the_run_without_the_operators_words(world, to, fields):
    row = pressed_row(world, "Runs")

    refused = post_state(world, row, to, **fields)

    assert refused.status_code != 200 and CANNOT_WAIT in codes_of(refused)
    passed = post_state(world, row, to, operator_said=True, **fields)
    assert passed.status_code == 200, passed.json()
    assert passed.json()["left_run"] and row_of(world, row)["run_at"] is None


def test_a_tab_cannot_write_whom_a_row_of_the_run_waits_on_but_asks_the_operator_and_waits_outside_it(world):
    row, asked, outside = pressed_row(world, "Runs"), pressed_row(world, "Asked"), tab_row(world, "Outside")
    pass_minutes(world)

    refused = world.client.patch(f"/deck/items/personal/{row}", json={"tab": "ses_deck", "changes": {"waiting_on": "operator", "next_check": NEXT_CHECK}})

    assert refused.status_code != 200 and CANNOT_WAIT in codes_of(refused)
    assert world.client.post(f"/deck/items/personal/{asked}/ask", json={"tab": "ses_deck", **QUESTION}).status_code == 200
    assert post_state(world, outside, "waiting", waiting_on="a supplier", next_check=NEXT_CHECK).status_code == 200


def test_a_press_of_a_waiting_row_takes_its_wait_off(world):
    row = screen_row(world, "Waits")
    move(world, row, "waiting", waiting_on="a supplier", next_check=NEXT_CHECK, hold_reason=HELD)

    press(world, row)

    found = row_of(world, row)
    assert (found["state"], found["waiting_on"], found["next_check"]) == ("todo", None, None)


def test_a_row_that_waits_and_a_row_the_operator_stopped_are_not_drawn_into_the_run(world):
    waits = tab_row(world, "Waits")
    move(world, waits, "waiting", waiting_on="a supplier", next_check=NEXT_CHECK)
    below = tab_row(world, "Below the stopped one")
    stopped = tab_row(world, "Stopped", needs=(below,))
    press(world, stopped)
    stop(world, stopped)
    pressed_row(world, "After", CLIENT_TIER_ID, needs=(waits, stopped))

    later(world)

    assert [row_of(world, item)["run_at"] for item in (waits, stopped)] == [None, None]
    assert said(world, "run_start", below) == 0 and row_of(world, below)["run_at"] is None


def test_the_word_of_a_held_row_goes_again_only_while_what_holds_it_is_outside_the_run(world):
    waits = tab_row(world, "Waits")
    move(world, waits, "waiting", waiting_on="a supplier", next_check=NEXT_CHECK)
    held = pressed_row(world, "Held", CLIENT_TIER_ID, needs=(waits,))
    later(world)
    first = said(world, "run_blocked", held)
    assert first
    later(world, 21)
    assert said(world, "run_blocked", held) == first

    later(world, 40)

    assert said(world, "run_blocked", held) == first + 2  # the tier that holds the row in the way and the tier of the held row


def test_a_row_of_a_tab_that_stands_at_a_limit_is_red_with_the_reason_and_told_nothing_for_a_day(world, monkeypatch):
    row = pressed_row(world, "At a limit")
    before = messages(world, row)
    stopped = limited(world, monkeypatch, "ses_deck")

    over_a_day(world)

    assert messages(world, row) == before and not {"nudged", "stuck"} & set(marks(world, row))
    run = row_of(world, row)["run"]
    assert run["stuck"] and run["stop"] == "usage_limit"

    stopped.clear()
    later(world, 1)
    assert nudges(world, row) == 1 and not row_of(world, row)["run"]["stuck"]


def test_a_word_to_start_that_waits_for_the_account_hold_is_the_only_one_that_arrives(world, hold):
    hold.stop("ses_deck")
    row = pressed_row(world, "Held by the account")

    over_a_day(world)

    assert messages(world, row) == 0 and not {"nudged", "stuck"} & set(marks(world, row))
    assert row_of(world, row)["run"]["stop"] == "hold_line"

    hold.lift()
    world.screen.portal.call(notice_sender.resend_owed)
    assert settled()
    later(world, 1)
    later(world, 17)
    assert messages(world, row) == 1
    later(world, 3)
    assert nudges(world, row) == 1


# --- nothing is told where nothing stands still ---

def test_a_book_with_nothing_stopped_is_told_nothing_for_a_day(world):
    done = pressed_row(world, "Done")
    start(world, done)
    move(world, done, "done", evidence="x https://example.test/proof")
    outside = tab_row(world, "Waits outside")
    move(world, outside, "waiting", waiting_on="a supplier", next_check=NEXT_CHECK)
    tab_row(world, "Not taken up")
    at_work = pressed_row(world, "At work")
    start(world, at_work)
    world.working.add("ses_deck")
    world.typed.clear()

    for _ in range(24):
        later(world, 60)
        log(world, at_work)

    assert world.typed == []


def test_a_row_the_operator_stopped_and_a_row_that_waits_for_their_answer_are_told_nothing_for_a_day(world):
    out = pressed_row(world, "Taken out")
    stop(world, out)
    on_words = pressed_row(world, "Stopped by words")
    assert post_state(world, on_words, "waiting", waiting_on="a supplier", next_check=NEXT_CHECK, hold_reason=HELD, operator_said=True).status_code == 200
    asked = pressed_row(world, "Asked")
    pass_minutes(world)
    assert world.client.post(f"/deck/items/personal/{asked}/ask", json={"tab": "ses_deck", **QUESTION}).status_code == 200
    assert settled()
    world.typed.clear()

    over_a_day(world)

    assert [text for _tab, text in world.typed if any(names(text, item) for item in (out, on_words, asked))] == []


def test_a_row_taken_up_by_a_tab_of_the_other_machine_is_counted_and_not_told(world, monkeypatch):
    def look(tab_id: str) -> run_state.TabWork:
        return run_state.TabWork(unknown=":" in tab_id)

    monkeypatch.setattr(run_door, "read_tab_work", look)
    row = pressed_row(world, "Elsewhere")
    database = open_books.database_of(read_declarations().find("personal"))
    pass_minutes(world)
    with database.transaction() as connection:
        before, now = item_rows.get(connection, row), database.now()
        item_rows.replace(connection, before.with_changes(state=State.DOING, updated_at=now))
        event_log.append(connection, row, now, Writer(WriterKind.TAB, "other:ses_far", tier=DECK_TIER_ID), EventKind.STARTED, {"session_id": "conv-far"})
    world.typed.clear()

    over_a_day(world)

    assert messages(world, row) == 0 and not row_of(world, row)["run"]["stuck"]
    assert row in run_service.patrol(database, look).unknown

