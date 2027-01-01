"""A tab of a tier that does not hold a row writes what it found on it (`tabs deck log`): the entry goes into the record of an open row alone, marked
with the writer's tier, the tier that holds the row is told once, and nothing takes the entry for the holder working on the row."""
from __future__ import annotations

import pytest

from backend.cli.deck_text import wrote_text
from backend.deck.doors import logged_door, notice_sender
from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.notice import Notice
from backend.deck.rules import held_rows
from backend.deck.rules.last_writer import last_tab_writer
from backend.deck.vocabulary import EventKind, Level, NoticeKind, State, WriterKind
from backend.tests.deck.deck_env import CLIENT_TIER_ID, DECK_TIER, DECK_TIER_ID, deck_env, make_do, wait_for  # noqa: F401
from backend.tests.deck.run_look_env import later, pass_minutes, press, screen_row, start, told, world  # noqa: F401
from backend.tests.deck.test_work_folder import _codes, _log, _project, _record, _task, _work, agent_folder  # noqa: F401


def _guest_log(env, item: int, **body):
    return env.client.post(f"/deck/items/personal/{item}/log", json={"tab": "ses_client", **body})


def _entry_notices(env) -> list[tuple[str, str]]:
    assert wait_for(lambda: not notice_sender._tasks)
    return [(tab, text) for tab, text in env.typed if 'kind="logged"' in text]


def _logged(env, item: int) -> list[dict]:
    return [event["payload"] for event in _record(env, item)["events"] if event["kind"] == "logged"]


@pytest.mark.parametrize("has_folder", [False, True])
def test_the_entry_of_another_tier_goes_into_the_record_alone_and_the_holder_is_told_once(deck_env, agent_folder, has_folder) -> None:
    task = _task(deck_env, _project(deck_env))
    log_md = agent_folder / _work(deck_env, task).json()["work_path"] / "log.md" if has_folder else None
    before = log_md.read_text() if log_md else None

    said = _guest_log(deck_env, task, what="the screen shows 12 rows\nand a second line")

    assert said.status_code == 200, said.text
    answer = wrote_text(said.json(), "経緯に 1 件足しました")
    assert answer.startswith("行の記録に 1 件足しました") and DECK_TIER_ID in answer and "/work/" not in answer
    assert _logged(deck_env, task) == [{"what": "the screen shows 12 rows\nand a second line", "guest": True, "by_tier": CLIENT_TIER_ID}]
    (note,) = _record(deck_env, task)["notes"]
    assert (note["writer_id"], note["guest"]) == (CLIENT_TIER_ID, True)
    if log_md:
        assert log_md.read_text() == before
    else:
        assert not (agent_folder / DECK_TIER / "work").exists()
    ((tab, text),) = _entry_notices(deck_env)
    assert tab == "ses_deck" and "second line" not in text
    for part in (f'item="{task}"', CLIENT_TIER_ID, "> the screen shows 12 rows", f"tabs deck record {task} --book personal", "着手の合図でもありません"):
        assert part in text


def test_a_folder_made_later_takes_in_the_holders_entries_and_not_the_other_tiers(deck_env, agent_folder) -> None:
    task = _task(deck_env, _project(deck_env))
    assert _guest_log(deck_env, task, what="read by another tier").status_code == 200
    _log(deck_env, task, what="built by the holder")

    written = (agent_folder / _work(deck_env, task).json()["work_path"] / "log.md").read_text()

    assert "built by the holder" in written and "read by another tier" not in written


@pytest.mark.parametrize("body, code, words", [
    ({"decided": "keep it"}, "decided_by_holder", "決めは持つ段が書きます"),
    ({"next": "ship it"}, "next_by_holder", "次の 1 手は持つ段が書きます"),
    ({"name": "mine"}, "not_your_row", "--name を外した"),
])
def test_another_tier_writes_what_happened_only(deck_env, agent_folder, body, code, words) -> None:
    task = _task(deck_env, _project(deck_env))

    refused = _guest_log(deck_env, task, what="the value is 12", **body)

    assert (refused.status_code, _codes(refused)) == (403, [code]) and words in refused.json()["detail"]["message"]
    assert _logged(deck_env, task) == [] and _entry_notices(deck_env) == []
    assert not (agent_folder / DECK_TIER / "work").exists()


@pytest.mark.parametrize("closing", [{"to": "done", "evidence": "x https://example.test/proof"}, {"to": "cancelled", "reason": "not needed"}])
def test_a_closed_row_takes_no_entry_of_another_tier_and_says_where_to_return_the_value(deck_env, agent_folder, closing) -> None:
    task = _task(deck_env, _project(deck_env))
    assert deck_env.client.post(f"/deck/items/personal/{task}/state", json={"tab": "ses_deck", **closing}).status_code == 200

    refused = _guest_log(deck_env, task, what="too late")

    assert (refused.status_code, _codes(refused)) == (409, [f"closed_to_guests:{DECK_TIER_ID}"])
    said = refused.json()["detail"]["message"]
    assert DECK_TIER_ID in said and "`tabs send <id> <本文の file>`" in said, "a tier is no receiver of `tabs send`: the id of its tab is"
    assert _logged(deck_env, task) == [] and _entry_notices(deck_env) == []


def test_an_entry_on_a_row_of_the_operators_is_told_to_the_tab_that_made_it(deck_env, agent_folder) -> None:
    item = make_do(deck_env, _project(deck_env))

    assert _guest_log(deck_env, item, what="the key was seen").status_code == 200

    assert [tab for tab, _ in _entry_notices(deck_env)] == ["ses_deck"]


def test_a_tab_that_may_not_read_the_book_is_told_of_the_entry_without_its_words(deck_env) -> None:
    notice = Notice(NoticeKind.LOGGED, DECK_TIER_ID, 1, f"{DECK_TIER_ID}\nthe figure of the customer")

    kept_out = deck_env.client.portal.call(logged_door.for_tab, "company", notice, "ses_deck")
    reader = deck_env.client.portal.call(logged_door.for_tab, "company", notice, "ses_company")

    assert kept_out.detail == DECK_TIER_ID and reader.detail == notice.detail


@pytest.mark.parametrize("tab, told_again", [("ses_client", 1), ("ses_deck", 0)])
def test_only_the_holders_entry_says_that_a_row_of_the_run_is_in_hand(world, tab, told_again) -> None:
    item = screen_row(world, "Row")
    press(world, item)
    start(world, item)
    pass_minutes(world, 18)

    assert world.client.post(f"/deck/items/personal/{item}/log", json={"tab": tab, "what": "looked at it"}).status_code == 200
    later(world, 3)

    assert len(told(world, "run_nudge")) == told_again


def test_the_entry_of_another_tier_neither_moves_a_row_that_holds_others_nor_says_which_tab_works_it() -> None:
    line = Event(1, 1, "2099-12-01T09:00:00+09:00", WriterKind.TAB, "ses_client", EventKind.LOGGED,
                 {"what": "looked", "guest": True, "by_tier": CLIENT_TIER_ID})
    row = Item(level=Level.TASK, title="Row", state=State.DOING)

    assert held_rows.last_move(row, [line]) is None and last_tab_writer([line]) is None
