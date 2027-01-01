"""The door of the watch for a stall over the declared books: nothing without the setting, the notice of a slip reaching the tab of the tier of the
setting, the command of the pull requests run with its limit, and a notice that is about no row naming none and written on none."""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import timedelta

import pytest

from backend.deck.doors import notice_sender, open_books, slip_watch_door
from backend.deck.service import pending_notice_service
from backend.deck.store import slip_watch_store
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import utc_now
from backend.tests.deck.deck_env import DECK_TIER_ID, deck_env, wait_for  # noqa: F401
from backend.tests.deck.run_look_env import close, later, press, record_of, row_of, screen_row, told, world  # noqa: F401


@pytest.fixture
def watched(world, tmp_path, monkeypatch):
    """`world` with the memory of the watch in the folder of the test, and the setting: `watch.command` is a file of Python the watch runs."""
    monkeypatch.setattr(slip_watch_store, "DECK_SLIP_WATCH_PATH", tmp_path / "deck_slip_watch.json")
    listing = tmp_path / "pulls.py"
    world.listing = listing
    world.guard.configure(deck_slip_watch={"tier": DECK_TIER_ID, "pulls_command": [sys.executable, str(listing)]})
    listing.write_text("print('[]')")
    return world


def _look(env, hours: float = 0) -> int:
    async def run() -> int:
        kept = await slip_watch_door.look_in_books(utc_now() + env.ahead[0] + timedelta(hours=hours))
        await asyncio.gather(*list(notice_sender._tasks))
        return kept

    return asyncio.run(run())


def _list(env, *numbers: int) -> None:
    since = (utc_now() - timedelta(hours=2)).isoformat()
    pulls = [{"repo": "client", "number": number, "url": f"https://example.test/pull/{number}", "green_since": since} for number in numbers]
    env.listing.write_text(f"print({json.dumps(json.dumps(pulls))})")


def test_without_the_setting_nothing_is_read_or_run(world, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(slip_watch_store, "DECK_SLIP_WATCH_PATH", tmp_path / "deck_slip_watch.json")

    async def never(*args, **kwargs):
        raise AssertionError("the command ran")

    monkeypatch.setattr(slip_watch_door, "run_check_process", never)
    monkeypatch.setattr(slip_watch_door, "_pictures_of", lambda books: pytest.fail("the books were read"))
    press(world, screen_row(world, "Wire it"))
    assert _look(world) == 0
    assert not (tmp_path / "deck_slip_watch.json").exists()


def test_an_end_that_moved_half_a_day_reaches_the_tab_of_the_tier_once(watched) -> None:
    row = screen_row(watched, "Wire it")
    press(watched, row)
    assert _look(watched) == 0
    assert _look(watched, 11) == 0
    assert _look(watched, 12.1) == 1
    assert _look(watched, 26) == 0
    ((tab, text),) = told(watched, "slipping", row)
    assert tab == "ses_deck" and f"`tabs deck show {row} --book personal`" in text and "Wire it" not in text
    print(text)


def test_a_row_the_patrol_of_the_run_marks_stuck_is_still_told_once(watched) -> None:
    row = screen_row(watched, "Wire it")
    press(watched, row)
    assert _look(watched) == 0
    later(watched)
    later(watched)
    assert row_of(watched, row)["run"]["stuck"] is True
    assert _look(watched) == 0
    assert _look(watched, 11) == 0
    assert _look(watched, 12) == 1
    assert _look(watched, 25) == 0
    ((tab, text),) = told(watched, "slipping", row)
    assert tab == "ses_deck"


def test_a_notice_about_no_row_names_none_and_stays_owed_when_the_row_it_hangs_on_closes(watched) -> None:
    row = screen_row(watched, "Wire it")
    watched.fail["ses_deck"] = RuntimeError("the tab is not there")
    _list(watched, 7)
    assert _look(watched) == 1
    assert told(watched, "slipping") == []
    close(watched, row)
    watched.fail.clear()
    database = open_books.database_of(read_declarations().find("personal"))
    (owed,) = [pending for pending in pending_notice_service.owed_notices(database) if pending.notice.kind.value == "slipping"]
    # a refused notice waits before it is tried again
    watched.ahead[0] += timedelta(hours=2)
    watched.screen.portal.call(notice_sender.resend_owed)
    ((tab, text),) = told(watched, "slipping")
    assert tab == "ses_deck" and "client #7" in text
    assert 'item="' not in text and f"#{owed.notice.item_id} " not in text and "tabs deck show" not in text
    assert all(str(line["payload"].get("notice_unreached")) != str(owed.id) for line in record_of(watched, owed.notice.item_id))
    print(text)


def test_two_pull_requests_make_one_notice_and_a_command_that_fails_forgets_nothing(watched, caplog) -> None:
    screen_row(watched, "Wire it")
    _list(watched, 7, 8)
    assert _look(watched) == 1
    assert _look(watched) == 0
    for broken in ("raise SystemExit(3)", "print('a secret word')"):
        watched.listing.write_text(broken)
        assert _look(watched) == 0
    assert "a secret word" not in caplog.text
    _list(watched, 7, 8)
    assert _look(watched) == 0
    assert len(told(watched, "slipping")) == 1


def test_a_command_over_its_limit_says_nothing_and_the_pull_requests_told_stay_told(watched, monkeypatch) -> None:
    screen_row(watched, "Wire it")
    _list(watched, 7)
    assert _look(watched) == 1
    monkeypatch.setattr(slip_watch_door, "PULLS_TIMEOUT_SEC", 0.2)
    watched.listing.write_text("import time\ntime.sleep(60)")
    assert _look(watched) == 0
    monkeypatch.setattr(slip_watch_door, "PULLS_TIMEOUT_SEC", 20.0)
    _list(watched, 7)
    assert _look(watched) == 0
    assert slip_watch_store.load().pulls == (("client", 7),)
