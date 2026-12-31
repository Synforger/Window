"""A tab puts what was asked for in a conversation into the run: only on the operator's words, on a record that says they asked, or as what such a row needs first,
and only for a row its tier holds or asked for. The row is looked after as one the operator pressed run on, a take-up puts an asked-for row in by itself, and the
record says which way a row came in."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.deck.doors import notice_sender, run_door
from backend.deck.rules import run_state
from backend.deck.service import item_service, read_service, run_service
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.deck.vocabulary import State
from backend.tests.deck.builders import ESTIMATES, HUMAN, build_tree, tab, task
from backend.tests.deck.deck_env import CLIENT_TIER_ID, DECK_TIER_ID, deck_env, make_tree, wait_for  # noqa: F401
from backend.tests.deck.relay.two_machines import machines as two_machines_env  # noqa: F401

ALPHA_TIER = "agent_a:tiers/AP"
ALPHA = tab(ALPHA_TIER, "ses_alpha")
HELD = "The day was asked for"
# Words a row may be made from that ask for nothing, and words that ask.
COMPLAINT = "どうしてその要らない所まで調べる設定がそもそも存在してしまうのか"
REQUEST = "そろそろ直してくれ途中で止まるのを"


def made(env, project: int, title: str, *, assignee: str = DECK_TIER_ID, needs: tuple[int, ...] = (), by_operator: bool = False, **body) -> int:
    """A task under `project`, made by the Deck tab (by the operator's screen with `by_operator`)."""
    fields = {"level": "task", "parent_id": project, "title": title, "assignee": assignee, "done_condition": "it works", "start_planned": "2099-12-01",
              "due": "2099-12-20", "hold_reason": HELD, "no_depends": not needs, **ESTIMATES}
    fields.update(body.pop("fields", {}))
    if by_operator:
        answer = env.screen.post("/deck/operator/items", json={"book": "personal", "fields": fields})
    else:
        answer = env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "fields": fields, "depends": list(needs) or None, **body})
    assert answer.status_code == 200, answer.text
    item_id = answer.json()["item"]["id"]
    if by_operator:
        for other in needs:
            assert env.screen.post("/deck/operator/links", json={"book": "personal", "item_id": item_id, "kind": "depends", "other_id": other}).status_code == 200
    return item_id


def add(env, *items: int, tab_id: str = "ses_deck", **words):
    return env.client.post("/deck/items/personal/run", json={"tab": tab_id, "items": list(items), **words})


def rows_of(env) -> dict[int, dict]:
    return {row["id"]: row for book in env.screen.get("/deck/operator/items", params={"book": "personal"}).json()["books"] for row in book["items"]}


def told(env, kind: str) -> list[tuple[str, str]]:
    return [(tab_id, text) for tab_id, text in env.typed if f'kind="{kind}"' in text]


def settled() -> bool:
    return wait_for(lambda: not notice_sender._tasks)


def run_lines(env, item: int) -> list[str]:
    events = env.client.get(f"/deck/items/personal/{item}/record", params={"tab": "ses_deck"}).json()["events"]
    return [event["payload"]["run"] for event in events if event["kind"] == "patrolled" and "run" in event["payload"]]


def test_a_row_with_no_words_and_no_record_of_the_operators_ask_is_refused(deck_env):
    project = make_tree(deck_env)["project"]
    own = made(deck_env, project, "Own idea")
    only_the_request = made(deck_env, project, "Only the request", fields={"request_text": "please do it"})

    answer = add(deck_env, own, only_the_request).json()

    assert answer == {"ok": True, "started": [], "refused": [{"item": own, "code": "run_needs_operator_words"},
                                                              {"item": only_the_request, "code": "run_needs_operator_words"}]}
    assert rows_of(deck_env)[own]["run_at"] is None and rows_of(deck_env)[only_the_request]["run_at"] is None


def test_a_quote_the_conversation_does_not_hold_is_refused_and_one_it_holds_puts_the_row_in(deck_env, monkeypatch):
    own = made(deck_env, make_tree(deck_env)["project"], "Own idea")
    monkeypatch.setattr("backend.routes.deck.operator_quote_is_said", lambda tab_id, quote: quote == "do that one")

    refused = add(deck_env, own, operator_quote="never said")

    assert refused.status_code == 409 and refused.json()["detail"]["params"]["codes"] == ["operator_quote_not_found"]
    assert rows_of(deck_env)[own]["run_at"] is None
    assert add(deck_env, own, operator_quote="do that one").json()["started"] == [own]
    assert rows_of(deck_env)[own]["started_by"]["kind"] == "talk"


def test_a_row_another_tier_holds_and_asked_for_is_not_the_tabs(deck_env):
    project = make_tree(deck_env)["project"]
    theirs = made(deck_env, project, "Theirs", assignee=CLIENT_TIER_ID, by_operator=True)

    answer = add(deck_env, theirs, 9999, operator_said=True).json()

    assert answer["started"] == [] and answer["refused"] == [{"item": theirs, "code": "run_not_yours"}, {"item": 9999, "code": "not_found"}]


def test_a_row_the_tab_asked_another_tier_for_is_put_in_and_its_holder_told(deck_env):
    asked = made(deck_env, make_tree(deck_env)["project"], "Asked of the client tier", assignee=CLIENT_TIER_ID)
    assert settled()
    deck_env.typed.clear()

    assert add(deck_env, asked, operator_said=True).json()["started"] == [asked]

    assert settled()
    (tab_id, text), = told(deck_env, "run_start")
    assert tab_id == "ses_client" and f"#{asked}" in text and "会話の頼みで実行中に入った行です" in text


def test_the_tabs_own_row_is_written_down_as_told_and_nothing_is_sent(deck_env):
    own = made(deck_env, make_tree(deck_env)["project"], "Mine")

    assert add(deck_env, own, operator_said=True).json() == {"ok": True, "started": [own], "refused": []}

    assert settled() and told(deck_env, "run_start") == [] and run_lines(deck_env, own) == ["told"]
    deck_env.screen.portal.call(run_door.look_in_books)
    assert settled() and told(deck_env, "run_start") == []
    assert add(deck_env, own, operator_said=True).json()["refused"] == [{"item": own, "code": "already_running"}]


def test_what_an_asked_for_row_needs_first_goes_in_through_every_step(deck_env):
    project = make_tree(deck_env)["project"]
    deepest = made(deck_env, project, "Deepest")
    middle = made(deck_env, project, "Middle", needs=(deepest,))
    asked = made(deck_env, project, "Asked", needs=(middle,), by_operator=True)

    assert add(deck_env, deepest, middle).json()["started"] == []
    assert add(deck_env, deepest, asked).json()["started"] == [deepest, asked]
    assert add(deck_env, middle).json()["started"] == [middle]


def test_a_row_being_worked_on_is_put_in_by_a_tab_and_refused_by_the_screen(deck_env):
    project = make_tree(deck_env)["project"]
    doing = made(deck_env, project, "At work")
    assert deck_env.client.post(f"/deck/items/personal/{doing}/start", json={"tab": "ses_deck", "session_id": "conv-ses_deck"}).status_code == 200
    assert rows_of(deck_env)[doing]["run_at"] is None

    screen = deck_env.screen.post(run_door.RUN_PATH, json={"rows": [{"book": "personal", "item": doing}]}).json()

    assert screen["refused"] == [{"book": "personal", "item": doing, "code": "not_runnable:doing"}]
    assert add(deck_env, doing, operator_said=True).json()["started"] == [doing]
    assert settled() and run_lines(deck_env, doing) == []


def test_taking_up_a_row_the_operator_made_or_gave_on_the_screen_puts_it_in_and_no_other(deck_env):
    project = make_tree(deck_env)["project"]
    asked = made(deck_env, project, "Asked", by_operator=True)
    on_words = made(deck_env, project, "On their words", operator_said=True)
    only_the_request = made(deck_env, project, "Only the request", fields={"request_text": "please do it"})
    pressed = made(deck_env, project, "Pressed", by_operator=True)
    assert deck_env.screen.post(run_door.RUN_PATH, json={"rows": [{"book": "personal", "item": pressed}]}).status_code == 200
    before = rows_of(deck_env)[pressed]["run_at"]

    for item in (asked, on_words, only_the_request, pressed):
        answer = deck_env.client.post(f"/deck/items/personal/{item}/start", json={"tab": "ses_deck", "session_id": "conv-ses_deck"})
        assert answer.status_code == 200 and answer.json()["item"]["state"] == "doing"

    rows = rows_of(deck_env)
    assert [rows[item]["started_by"] and rows[item]["started_by"]["kind"] for item in (asked, on_words, only_the_request, pressed)] == ["given", None, None, "screen"]
    assert rows[pressed]["run_at"] == before


def test_the_words_a_row_was_made_on_say_why_it_is_there_and_do_not_put_it_in(deck_env):
    project = make_tree(deck_env)["project"]
    on_words = made(deck_env, project, "Made on their words", operator_said=True)

    assert add(deck_env, on_words).json()["refused"] == [{"item": on_words, "code": "run_needs_operator_words"}]
    assert rows_of(deck_env)[on_words]["run_at"] is None and rows_of(deck_env)[on_words]["asked_words"] == "go ahead"
    assert add(deck_env, on_words, operator_said=True).json()["started"] == [on_words]


def test_words_that_ask_for_nothing_are_no_grounds_for_a_run(deck_env, monkeypatch):
    monkeypatch.setattr("backend.routes.deck.operator_quote_is_said", lambda tab_id, quote: True)
    project = make_tree(deck_env)["project"]
    own = made(deck_env, project, "Own idea")
    given = made(deck_env, project, "Given", by_operator=True)

    answer = add(deck_env, own, given, operator_quote=COMPLAINT).json()

    assert answer["started"] == [given] and answer["refused"] == [{"item": own, "code": "run_words_not_a_request"}]
    assert rows_of(deck_env)[given]["started_by"]["kind"] == "given", "the words that asked for nothing are not why it went in"
    assert add(deck_env, own, operator_quote=REQUEST).json()["started"] == [own]


def test_words_that_ask_for_nothing_do_not_bring_back_a_row_the_operator_stopped(deck_env, monkeypatch):
    monkeypatch.setattr("backend.routes.deck.operator_quote_is_said", lambda tab_id, quote: True)
    item = made(deck_env, make_tree(deck_env)["project"], "Stopped", by_operator=True)
    for path in (run_door.RUN_PATH, run_door.STOP_PATH):
        assert deck_env.screen.post(path, json={"rows": [{"book": "personal", "item": item}]}).status_code == 200

    assert add(deck_env, item, operator_quote=COMPLAINT).json()["refused"] == [{"item": item, "code": "run_words_not_a_request"}]
    assert add(deck_env, item, operator_quote=REQUEST).json()["started"] == [item]


def test_a_book_kept_on_the_other_machine_takes_the_add_with_the_words_read_here(two_machines_env):
    env = two_machines_env
    ids = make_tree(env)

    assert add(env, ids["task"]).json()["refused"] == [{"item": ids["task"], "code": "run_needs_operator_words"}]
    assert add(env, ids["task"], operator_quote="put it in").json() == {"ok": True, "started": [ids["task"]], "refused": []}
    assert rows_of(env)[ids["task"]]["started_by"]["kind"] == "talk"


def test_a_row_the_operator_stopped_goes_back_only_by_their_press_or_their_words(deck_env):
    project = make_tree(deck_env)["project"]
    needed = made(deck_env, project, "Needed first")
    asked = made(deck_env, project, "Asked", needs=(needed,), by_operator=True)

    def screen(path: str, *items: int):
        assert deck_env.screen.post(path, json={"rows": [{"book": "personal", "item": item} for item in items]}).status_code == 200

    screen(run_door.RUN_PATH, needed, asked)
    screen(run_door.STOP_PATH, needed)

    assert add(deck_env, needed).json()["refused"] == [{"item": needed, "code": "run_stopped_by_operator"}]
    screen(run_door.STOP_PATH, asked)
    assert add(deck_env, needed, asked).json()["refused"] == [{"item": needed, "code": "run_stopped_by_operator"},
                                                              {"item": asked, "code": "run_stopped_by_operator"}]
    closed = deck_env.screen.post(f"/deck/operator/items/personal/{needed}/state", json={"to": "cancelled", "reason": "not needed"})
    assert closed.status_code == 200
    started = deck_env.client.post(f"/deck/items/personal/{asked}/start", json={"tab": "ses_deck", "session_id": "conv-ses_deck"})
    assert started.status_code == 200 and rows_of(deck_env)[asked]["run_at"] is None

    assert add(deck_env, asked, operator_said=True).json()["started"] == [asked]


def test_the_operators_press_puts_a_stopped_row_back(deck_env):
    item = made(deck_env, make_tree(deck_env)["project"], "Stopped", by_operator=True)
    for path in (run_door.RUN_PATH, run_door.STOP_PATH, run_door.RUN_PATH):
        assert deck_env.screen.post(path, json={"rows": [{"book": "personal", "item": item}]}).status_code == 200

    assert rows_of(deck_env)[item]["started_by"]["kind"] == "screen"


class Clock:
    """A clock that stands still until a test moves it."""

    def __init__(self) -> None:
        self.time = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.time


def test_the_patrol_tells_again_a_tabs_own_row_after_twenty_minutes_and_finds_it_stuck_after_twenty_more():
    clock = Clock()
    with DeckDatabase.open(MEMORY_PATH, clock=clock) as database:
        project = build_tree(database)["project"]
        item = item_service.create_item(database, HUMAN, task(parent_id=project, assignee=ALPHA_TIER, **ESTIMATES)).id
        assert run_service.add(database, ALPHA, [item]).calls == ()
        assert read_service.get_item(database, item).state is State.TODO

        clock.time += timedelta(minutes=19)
        assert run_service.patrol(database, lambda tab_id: run_state.TabWork()) == run_service.Patrolled()
        clock.time += timedelta(minutes=1)
        assert run_service.patrol(database, lambda tab_id: run_state.TabWork()).to_nudge == (run_service.Call(item, ALPHA_TIER),)
        clock.time += timedelta(minutes=19)
        assert run_service.patrol(database, lambda tab_id: run_state.TabWork()) == run_service.Patrolled()
        clock.time += timedelta(minutes=1)
        assert run_service.patrol(database, lambda tab_id: run_state.TabWork()).stuck == (item,)
        assert run_service.screen_fields(database, [item], lambda tab_id: False)[item]["run"]["stuck"]
