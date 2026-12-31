"""The doors of the operator's run: the tabs that hold the rows are told to start them (one notice for each tier, the next rows when their waits end, never the
same row twice), a tier with no tab gets one, a tab of the other machine is told there, a book kept on the other machine is written there, and a stop is said."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest

from backend.deck.doors import notice_sender, run_door
from backend.deck.doors.notice_relay import notice_carry
from backend.deck.notice import Notice
from backend.deck.rules import nudge_clock, run_state
from backend.deck.vocabulary import NoticeKind
from backend.sleep.record_facts import RecordFacts
from backend.sleep.sleep_judgement import SleepFacts
from backend.tab_work import work_sensors
from backend.tests.deck.builders import ACTUALS, ESTIMATES, HUMAN, asked_form
from backend.tests.deck.deck_env import CLIENT_TIER_ID, DECK_TIER, DECK_TIER_ID, deck_env, make_tree, wait_for  # noqa: F401
from backend.tests.deck.holder_env import agent_tree, record_placing
from backend.tests.deck.notice_relay.test_notice_relay import _company_tab, _forget, machines  # noqa: F401
from backend.tests.deck.relay.two_machines import machines as two_machines_env  # noqa: F401

ASK = {"question": "Which one?", "recommendation": "A", "candidates": ["A", "B"], "due": "2099-12-01", **asked_form(["A", "B"])}


def make(env, project: int, title: str, assignee: str, needs: tuple[int, ...] = ()) -> int:
    item = env.screen.post("/deck/operator/items", json={"book": "personal", "fields": {
        "level": "task", "parent_id": project, "title": title, "assignee": assignee, "done_condition": "it works",
        "start_planned": "2099-12-01", "due": "2099-12-20", **ESTIMATES, **ACTUALS}}).json()["item"]["id"]
    for other in needs:
        assert env.screen.post("/deck/operator/links", json={"book": "personal", "item_id": item, "kind": "depends", "other_id": other}).status_code == 200
    return item


def press(env, *items: int, path: str = run_door.RUN_PATH):
    return env.screen.post(path, json={"rows": [{"book": "personal", "item": item} for item in items]})


def stop(env, *items: int):
    return press(env, *items, path=run_door.STOP_PATH)


def rows_of(env) -> dict[int, dict]:
    return {row["id"]: row for book in env.screen.get("/deck/operator/items", params={"book": "personal"}).json()["books"] for row in book["items"]}


def told(env, kind: str) -> list[tuple[str, str]]:
    return [(tab, text) for tab, text in env.typed if f'kind="{kind}"' in text]


def settled() -> bool:
    return wait_for(lambda: not notice_sender._tasks)


def finish(env, item: int) -> None:
    assert env.screen.post(f"/deck/operator/items/personal/{item}/state", json={"to": "done", "evidence": "x https://example.test/proof"}).status_code == 200


def test_each_holding_tier_gets_one_notice_and_the_next_rows_are_told_when_their_waits_end(deck_env):
    project = make_tree(deck_env)["project"]
    one, two = make(deck_env, project, "One", DECK_TIER_ID), make(deck_env, project, "Two", DECK_TIER_ID)
    after = make(deck_env, project, "After", CLIENT_TIER_ID, needs=(one, two))
    by_hand = make(deck_env, project, "By hand", "operator")

    answer = press(deck_env, one, two, after, by_hand)

    assert {name: answer.json()[name] for name in ("ok", "started", "refused")} == {
        "ok": True, "started": [{"book": "personal", "item": item} for item in (one, two, after, by_hand)], "refused": []}
    assert settled()
    assert {row["id"]: row for row in answer.json()["items"]} == {item: rows_of(deck_env)[item] for item in (one, two, after, by_hand)}
    (tab, text), = told(deck_env, "run_start")
    assert tab == "ses_deck" and f"#{one}、 #{two}" in text and "子のタブに 1 本ずつ" in text and "問いで止まって" in text and f"#{after}" not in text
    assert all(rows_of(deck_env)[item]["run"] == {"at": rows_of(deck_env)[item]["run_at"], "done_event_id": None, "seen": False, "stuck": False, "blocker": None, "stop": None}
               for item in (one, two, after, by_hand))

    finish(deck_env, one)
    assert settled() and told(deck_env, "unblocked") == []
    finish(deck_env, two)
    assert settled()
    (tab, text), = told(deck_env, "unblocked")
    assert tab == "ses_client" and f'item="{after}"' in text and "実行中の行です。 始めてください" in text
    deck_env.screen.portal.call(run_door.look_in_books)
    assert settled() and len(told(deck_env, "run_start")) == 1


def test_a_row_outside_the_run_is_told_that_the_end_of_its_wait_is_no_start(deck_env):
    project = make_tree(deck_env)["project"]
    first = make(deck_env, project, "First", DECK_TIER_ID)
    # a row a tab made, which nobody asked for, does not go into the run by itself
    later = deck_env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "depends": [first], "fields": {
        "level": "task", "parent_id": project, "title": "Later", "assignee": CLIENT_TIER_ID, "done_condition": "it works",
        "start_planned": "2099-12-01", "due": "2099-12-20", **ESTIMATES, **ACTUALS}})
    assert later.status_code == 200, later.json()

    finish(deck_env, first)

    assert settled()
    (_, text), = told(deck_env, "unblocked")
    assert "始める合図ではありません" in text and "始めてください" not in text


def test_the_answer_to_a_question_of_a_run_row_says_to_go_on_with_it(deck_env):
    ids = make_tree(deck_env)
    assert press(deck_env, ids["task"]).status_code == 200
    assert deck_env.client.post(f"/deck/items/personal/{ids['task']}/ask", json={"tab": "ses_deck", **ASK}).status_code == 200

    assert deck_env.screen.post("/deck/operator/answer", json={"book": "personal", "item_id": ids["task"], "recommend": True}).status_code == 200

    assert settled()
    (tab, text), = told(deck_env, "answered")
    assert tab == "ses_deck" and "操作者の答えが入りました。 実行中の行です。 始めてください" in text


def test_a_tier_with_no_tab_gets_one_placed_and_is_told_there(deck_env, monkeypatch):
    ids = make_tree(deck_env)
    agent_tree(deck_env, monkeypatch)
    placed = record_placing(deck_env, monkeypatch)
    row = make(deck_env, ids["project"], "For a closed tab", DECK_TIER_ID)
    assert settled()
    del deck_env.tabs["ses_deck"]
    deck_env.typed.clear()

    assert press(deck_env, row).status_code == 200

    assert settled()
    assert [tier for _, tier in placed] == [DECK_TIER]
    assert [tab for tab, _ in told(deck_env, "run_start")] == ["ses_placed"]


def test_the_rows_that_cannot_be_run_are_refused_with_why(deck_env):
    ids = make_tree(deck_env)
    finish(deck_env, ids["task"])

    refused = deck_env.screen.post(run_door.RUN_PATH, json={"rows": [{"book": "personal", "item": ids["task"]}, {"book": "personal", "item": 9999},
                                                                      {"book": "nowhere", "item": 1}]}).json()

    assert refused["started"] == [] and sorted((row["item"], row["code"]) for row in refused["refused"]) == sorted(
        [(ids["task"], "not_runnable:done"), (9999, "not_found"), (1, "not_found")])


def test_the_answer_of_a_press_holds_the_rows_it_started_and_no_other(deck_env):
    project = make_tree(deck_env)["project"]
    first = make(deck_env, project, "First", DECK_TIER_ID)
    after = make(deck_env, project, "After", DECK_TIER_ID, needs=(first,))

    answer = press(deck_env, after).json()

    # what a pressed row needs is brought in by the patrol, not by the press
    assert settled()
    assert [row["id"] for row in answer["items"]] == [after] and rows_of(deck_env)[first]["run"] is None
    again = press(deck_env, after).json()
    assert again["started"] == [] and again["items"] == []


def test_a_stop_tells_the_holder_to_stop_the_row_it_began_and_not_to_begin_the_other(deck_env):
    project = make_tree(deck_env)["project"]
    begun, told_only = make(deck_env, project, "Begun", DECK_TIER_ID), make(deck_env, project, "Told", DECK_TIER_ID)
    press(deck_env, begun, told_only)
    assert deck_env.client.post(f"/deck/items/personal/{begun}/start", json={"tab": "ses_deck", "session_id": "conv-ses_deck"}).status_code == 200
    assert settled()

    answer = stop(deck_env, begun, told_only)

    assert answer.json()["stopped"] == [{"book": "personal", "item": begun}, {"book": "personal", "item": told_only}]
    assert settled()
    assert {row["id"]: row for row in answer.json()["items"]} == {item: rows_of(deck_env)[item] for item in (begun, told_only)}
    (tab, text), = told(deck_env, "run_stop")
    assert tab == "ses_deck" and f"#{begun} は区切りまで進めて" in text and f"#{told_only} は始めないでください" in text
    assert rows_of(deck_env)[begun]["run"] is None


def told_again_at_once(monkeypatch) -> None:
    """The first telling again and the red mark come with no wait, the telling after them an hour later."""
    monkeypatch.setattr(nudge_clock, "INTERVALS", (timedelta(), *nudge_clock.INTERVALS[1:]))
    monkeypatch.setattr(nudge_clock, "STUCK_AFTER", timedelta())


def test_the_patrol_tells_again_a_row_left_untaken(deck_env, monkeypatch):
    ids = make_tree(deck_env)
    press(deck_env, ids["task"])
    assert settled()
    told_again_at_once(monkeypatch)

    assert deck_env.screen.portal.call(run_door.look_in_books) == 1

    assert settled()
    (tab, text), = told(deck_env, "run_nudge")
    assert tab == "ses_deck" and "知らせ直し" in text
    assert deck_env.screen.portal.call(run_door.look_in_books) == 1
    assert rows_of(deck_env)[ids["task"]]["run"]["stuck"]


def test_a_row_being_worked_on_is_in_hand_while_its_tab_or_a_child_of_it_is_at_work(deck_env, monkeypatch):
    ids = make_tree(deck_env)
    tabs = {"ses_deck": SimpleNamespace(child=False, parent_id=None), "ses_child": SimpleNamespace(child=True, parent_id="ses_deck")}
    working: set[str] = set()
    monkeypatch.setattr(run_door, "sessions_meta", tabs)
    monkeypatch.setattr(run_door, "is_busy", lambda tab_id: tab_id in working)

    assert not run_door.is_at_work("ses_deck")
    working.add("ses_child")
    assert run_door.is_at_work("ses_deck") and not run_door.is_at_work("ses_other")
    assert rows_of(deck_env)[ids["task"]]["in_hand"] is False


@pytest.mark.parametrize(("facts", "working", "recent"), [
    ({"turn_open": True, "quiet_minutes": 0.0}, True, True),
    ({"quiet_minutes": 19.0}, False, True),
    ({"quiet_minutes": 21.0}, False, False),
    ({"quiet_minutes": 90.0, "foreign_processes": ("zsh",)}, True, False),
    ({"quiet_minutes": 90.0, "record": RecordFacts(wakeup_pending=True)}, True, False),
    ({"quiet_minutes": 90.0, "record": RecordFacts(cron_open=1)}, True, False),
    ({"quiet_minutes": 90.0, "turn_open": True, "ends_in_limit_stop": True}, False, False),
    ({"claude_running": False}, False, False),
])
def test_the_patrol_reads_of_a_tab_whether_it_works_and_whether_it_just_did(monkeypatch, facts, working, recent):
    read = SleepFacts(**{"claude_running": True, "record_found": True, **facts})
    monkeypatch.setattr(work_sensors, "sessions_meta", {"ses_deck": SimpleNamespace(child=False, parent_id=None, sleep=None)})
    monkeypatch.setattr(work_sensors, "gather", lambda tab_id, minutes, read_all: read)

    assert run_door.read_tab_work("ses_deck") == run_state.TabWork(working=working, recent=recent)


def test_a_tab_of_another_machine_is_read_as_unknown_and_not_as_stopped():
    assert run_door.read_tab_work("elsewhere:ses_far") == run_state.TabWork(unknown=True)
    assert run_door.stop_of_tab("elsewhere:ses_far") is None


def test_one_patrol_reads_each_tab_once_and_a_sleeping_or_unknown_one_not_at_all(monkeypatch):
    tabs = {"ses_deck": SimpleNamespace(child=False, parent_id=None, sleep=None),
            "ses_child": SimpleNamespace(child=True, parent_id="ses_deck", sleep=None),
            "ses_asleep": SimpleNamespace(child=True, parent_id="ses_deck", sleep=object())}
    read: list[str] = []

    def gathered(tab_id, minutes, read_all):
        read.append(tab_id)
        return SleepFacts(claude_running=True, record_found=True, quiet_minutes=90.0,
                          foreign_processes=("zsh",) if tab_id == "ses_child" else ())

    monkeypatch.setattr(run_door, "sessions_meta", tabs)
    monkeypatch.setattr(work_sensors, "sessions_meta", tabs)
    monkeypatch.setattr(work_sensors, "gather", gathered)
    look = run_door.patrol_look()

    assert look("ses_deck").working and look("ses_deck").working and not look("ses_elsewhere").working
    assert read == ["ses_deck", "ses_child"]


def test_the_patrol_tells_again_a_row_being_worked_on_that_no_tab_moves(deck_env, monkeypatch):
    ids = make_tree(deck_env)
    press(deck_env, ids["task"])
    started = deck_env.client.post(f"/deck/items/personal/{ids['task']}/start", json={"tab": "ses_deck", "session_id": "the-conversation"})
    assert started.status_code == 200 and settled()
    monkeypatch.setattr(run_state, "NUDGE_AFTER", run_state.NUDGE_AFTER * 0)
    told_again_at_once(monkeypatch)

    assert deck_env.screen.portal.call(run_door.look_in_books) == 1

    assert settled()
    (tab, _), = told(deck_env, "run_nudge")
    assert tab == "ses_deck"
    assert deck_env.screen.portal.call(run_door.look_in_books) == 1
    assert rows_of(deck_env)[ids["task"]]["run"]["stuck"] and rows_of(deck_env)[ids["task"]]["in_hand"] is False


def test_a_row_of_a_tier_whose_tab_wrote_it_on_the_other_machine_is_told_there(machines):
    ids = make_tree(machines)
    remote = _company_tab(machines, "ses_client")
    row = machines.client.post("/deck/items", json={"tab": remote, "book": "personal", "fields": {
        "level": "task", "start_planned": "2099-12-01", "due": "2099-12-19", "parent_id": ids["project"], "title": "Theirs", "assignee": "me",
        "done_condition": "it works", "no_depends": True, **ESTIMATES}}).json()["item"]["id"]
    _forget(machines, remote)

    assert press(machines, row).status_code == 200

    assert settled()
    (tab, _), = told(machines, "run_start")
    assert tab == "ses_client" and ("POST", notice_carry.PEER_NOTICE_PATH) in machines.state["calls"]


def test_a_row_written_from_another_tier_is_told_on_the_machine_its_tier_is_on(machines):
    ids = make_tree(machines)
    remote = _company_tab(machines, "ses_client")
    row = machines.client.post("/deck/items", json={"tab": remote, "book": "personal", "fields": {
        "level": "task", "start_planned": "2099-12-01", "due": "2099-12-19", "parent_id": ids["project"], "title": "Asked of the Deck tier",
        "assignee": DECK_TIER_ID, "done_condition": "it works", "no_depends": True, **ESTIMATES}}).json()["item"]["id"]
    _forget(machines, remote)
    assert settled()
    machines.state["calls"].clear()

    assert press(machines, row).status_code == 200

    assert settled()
    assert [tab for tab, _ in told(machines, "run_start")] == ["ses_deck"] and machines.state["calls"] == []


def test_a_book_kept_on_the_other_machine_is_run_and_stopped_by_that_machine(two_machines_env):
    env = two_machines_env
    ids = make_tree(env)

    pressed = press(env, ids["task"]).json()

    assert pressed == {"ok": True, "started": [{"book": "personal", "item": ids["task"]}], "refused": [], "items": []}
    assert env.machines.calls_to("/agent-messages/deck/relay")
    assert rows_of(env)[ids["task"]]["run"]["at"]
    assert stop(env, ids["task"]).json()["stopped"] == [{"book": "personal", "item": ids["task"]}]
    env.machines.down.add("home")
    assert press(env, ids["task"]).json()["refused"] == [{"book": "personal", "item": ids["task"], "code": "book_unreachable"}]


def test_a_carried_call_writes_into_the_book_it_was_judged_for_only(deck_env):
    ids = make_tree(deck_env)

    answer = deck_env.screen.portal.call(lambda: run_door.start(HUMAN, [("personal", ids["task"])], carried_book="company"))

    assert answer["started"] == [] and answer["refused"] == [{"book": "personal", "item": ids["task"], "code": "not_found"}]


def test_a_start_is_not_folded_into_the_message_of_a_press():
    """The order to start a run row stays a message of its own beside the `did` of the same press."""
    did = Notice(NoticeKind.DID, DECK_TIER_ID, 1, "Look at it")
    start = run_state.with_start_mark(Notice(NoticeKind.UNBLOCKED, DECK_TIER_ID, 2, "Look at it"))
    assert notice_sender._one_message_for_a_press([did, start]) == [did, start]


def test_a_row_the_other_machine_will_take_no_word_for_says_so_is_left_alone_by_the_patrol_and_is_tried_once_for_each_press(machines, monkeypatch):
    ids = make_tree(machines)
    remote = _company_tab(machines, "ses_client")
    row = machines.client.post("/deck/items", json={"tab": remote, "book": "personal", "fields": {
        "level": "task", "start_planned": "2099-12-01", "due": "2099-12-19", "parent_id": ids["project"], "title": "Theirs", "assignee": "me",
        "done_condition": "it works", "no_depends": True, **ESTIMATES}}).json()["item"]["id"]
    _forget(machines, remote)
    assert settled()
    machines.state["answer"] = (403, {"detail": {"code": "agent_message_peer_not_allowed", "message": "no"}})
    monkeypatch.setattr(nudge_clock, "INTERVALS", (timedelta(), *nudge_clock.INTERVALS[1:]))
    monkeypatch.setattr(nudge_clock, "STUCK_AFTER", timedelta())

    def calls() -> int:
        return sum(method == "POST" for method, _ in machines.state["calls"])

    machines.state["calls"].clear()
    assert press(machines, row).status_code == 200 and settled()
    card = rows_of(machines)[row]
    assert calls() == 1 and (card["run"]["stop"], card["run"]["stuck"], card["in_hand"]) == ("peer_account", True, False)
    for _ in range(3):
        machines.screen.portal.call(run_door.look_in_books)
        assert settled()
    assert calls() == 1
    assert press(machines, row).json()["refused"] == [] and settled()
    assert calls() == 2 and rows_of(machines)[row]["run"]["stop"] == "peer_account"
    finish(machines, row)
    assert rows_of(machines)[row]["run"]["stuck"] is False
