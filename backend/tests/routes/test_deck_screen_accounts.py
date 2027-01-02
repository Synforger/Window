"""The accounts the screen is told of. This machine (`home`) runs on `personal` and knows another one (`company`) whose table gives the
tier of the Deck tabs `work`; a row last written by a tab of that machine is reckoned in `work`. A screen of a machine that shows no other
machine is told of no account but its own; what the other machine carries here to read is answered whole."""
from __future__ import annotations

import json
import runpy
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import fastapi.routing
import pytest

from backend.accounts import tier_account_settings
from backend.accounts.tier_account_settings import tier_mark
from backend.deck.book_declaration import BookDeclaration
from backend.deck.doors import screen_route
from backend.deck.doors.caller import OPERATOR_WRITER
from backend.deck.doors.open_books import database_of
from backend.deck.doors.screen_route import without_other_accounts
from backend.deck.relay.relay_door import run_door
from backend.deck.relay.relayed_caller import relayed_screen
from backend.deck.rules.peer_table import PeerTable
from backend.deck.service import item_service
from backend.deck.store import peer_account_tables
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase
from backend.peers import peer_call, peer_health
from backend.routes import deck_operator
from backend.tests.deck.builders import tab
from backend.tests.deck.deck_env import DECK_TIER, DECK_TIER_ID, deck_env, make_tree  # noqa: F401
from backend.tests.deck.test_e2e_samples import ARGUMENTS, HELPERS

FAR = tab(DECK_TIER_ID, "company:ses_far")
RECEIVED_AT = "2026-12-13T00:00:00+00:00"
WEIGHTS = {"personal": 56.0, "work": 24.0}
RESET = 4101580800.0  # 2099-12-22: the window of `work` holds the due day of the rows


@pytest.fixture
def two_accounts(deck_env, tmp_path, monkeypatch):
    """`home` with the table of the other machine kept, a row of its own and a row last written by a tab of the other machine
    (`ids["far"]`). The other machine does not answer the screen's reads of its picture."""
    deck_env.guard.configure(machine_name="home", accounts={"personal": {}},
                             tier_accounts={"default": {"parent": "personal", "child": "personal"}},
                             agent_message_peers={"company": {"url": "http://company.test:8766", "address": "203.0.113.9"}})

    def no_answer(url, payload, timeout):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(peer_call, "_call_peer", no_answer)
    monkeypatch.setattr(peer_health, "tailnet_peers", SimpleNamespace(peer_status=lambda address: {"online": None, "last_seen": None}))
    monkeypatch.setattr(peer_account_tables, "PEER_ACCOUNTS_PATH", tmp_path / "peer_accounts.json")
    peer_account_tables.keep("company", PeerTable(RECEIVED_AT, ("personal", "personal"), {tier_mark(DECK_TIER): ("work", "work")},
                                                  WEIGHTS, {"work": RESET}))
    ids = make_tree(deck_env)
    made = deck_env.screen.post("/deck/operator/items", json={"book": "personal", "fields": {
        "level": "task", "no_depends": True, "parent_id": ids["project"], "title": "Far task", "assignee": DECK_TIER_ID,
        "done_condition": "it works", "start_planned": "2099-12-01", "due": "2099-12-20"}})
    ids["far"] = made.json()["item"]["id"]
    database = database_of(read_declarations().find("personal"))
    item_service.update_item(database, FAR, ids["far"], {"estimate_head_pct": 0.5, "estimate_children_pct": 0.2})
    item_service.record_actual(database, FAR, ids["far"], head_pct=0.25)
    deck_env.ids = ids
    return deck_env


def _rows(listed: dict) -> dict[int, dict]:
    return {row["id"]: row for book in listed["books"] if book["name"] == "personal" for row in book["items"]}


def _accounts_of(row: dict) -> set[str | None]:
    use = row["account_use"]
    return {share["account"] for kind in ("estimate", "spent", "left") for share in use[kind]}


def _outlook_accounts(answer: dict) -> list[str]:
    return [entry["account"] for entry in answer["accounts"]]


def test_a_screen_that_shows_no_other_machine_is_told_of_no_account_but_this_machines(two_accounts) -> None:
    env = two_accounts
    env.guard.configure(deck_show_other_machines=False)
    listed = env.screen.get("/deck/operator/items").json()
    rows = _rows(listed)
    assert rows[env.ids["far"]]["account_use"] == {"estimate": [], "spent": [], "left": []}, "kept an object, so no % field stands in for it"
    assert _accounts_of(rows[env.ids["task"]]) == {"personal"} and _accounts_of(rows[env.ids["project"]]) == {"personal"}
    assert [book["accounts_read_at"] for book in listed["books"] if book["name"] == "personal"] == [None]
    assert _outlook_accounts(env.screen.get("/deck/operator/outlook").json()) == ["personal"]
    written = env.screen.patch(f"/deck/operator/items/personal/{env.ids['far']}", json={"changes": {"next_step": "look"}})
    assert written.status_code == 200 and _accounts_of(written.json()["item"]) == set(), "the answer of a write too"


def test_the_rows_a_press_of_run_answers_with_name_no_other_account_either(two_accounts) -> None:
    env = two_accounts
    env.guard.configure(deck_show_other_machines=False)
    rows = [{"book": "personal", "item": env.ids[name]} for name in ("far", "task")]
    for path in ("/deck/operator/run", "/deck/operator/run/stop"):
        answered = env.screen.post(path, json={"rows": rows}).json()["items"]
        assert {row["id"] for row in answered} == {env.ids["far"], env.ids["task"]}, path
        assert all(_accounts_of(row) <= {"personal"} for row in answered), path


def test_a_screen_that_shows_the_other_machine_is_told_of_both_accounts(two_accounts) -> None:
    env = two_accounts
    listed = env.screen.get("/deck/operator/items").json()
    assert _accounts_of(_rows(listed)[env.ids["far"]]) == {"work"}
    assert _accounts_of(_rows(listed)[env.ids["project"]]) == {"personal", "work"}
    assert [book["accounts_read_at"] for book in listed["books"] if book["name"] == "personal"] == [RECEIVED_AT]
    assert _outlook_accounts(env.screen.get("/deck/operator/outlook").json()) == ["personal", "work"]


def _written_from_both_machines(env) -> int:
    """The far row written by the screen of the other machine too, waiting on a tab of it, with a line of work by its tab. → its id."""
    far = env.ids["far"]
    status, _ = env.client.portal.call(run_door, env.client.app, "PATCH", f"/deck/operator/items/personal/{far}", {},
                                       {"changes": {"waiting_on": "company:ses_other"}}, relayed_screen("company"))
    assert status == 200
    item_service.add_log_line(database_of(read_declarations().find("personal")), FAR, far, what="worked there")
    return far


def _record(answer: dict) -> tuple[set[str], list[dict]]:
    """Who wrote the lines and the notes of a record, and what its lines say."""
    return {line["writer_id"] for line in [*answer["events"], *answer["notes"]]}, [line["payload"] for line in answer["events"]]


def test_the_record_a_hiding_screen_reads_names_no_other_machine_and_says_no_percent_of_its_account(two_accounts) -> None:
    env = two_accounts
    far = _written_from_both_machines(env)
    env.guard.configure(deck_show_other_machines=False)
    answer = env.screen.get(f"/deck/operator/items/personal/{far}/record").json()
    writers, payloads = _record(answer)
    assert {"", "operator"} <= writers and not any("company" in writer for writer in writers)
    assert {"from": None, "to": "ses_other"} in [payload.get("waiting_on") for payload in payloads]
    assert not any(name.endswith("_pct") for payload in payloads for name in payload)
    assert not any(line["kind"] in ("estimate_changed", "actual_changed") for line in answer["events"]), "no line is left with nothing to say"


def test_a_row_says_which_percent_fields_are_of_another_account_and_keeps_their_values(two_accounts) -> None:
    env = two_accounts
    env.guard.configure(deck_show_other_machines=False)
    rows = _rows(env.screen.get("/deck/operator/items").json())
    far = rows[env.ids["far"]]
    assert far["hidden_pct"] == ["estimate_head_pct", "estimate_children_pct", "actual_head_pct"]
    assert (far["estimate_head_pct"], far["estimate_children_pct"], far["actual_head_pct"]) == (0.5, 0.2, 0.25)
    assert "hidden_pct" not in rows[env.ids["task"]]
    env.guard.configure(deck_show_other_machines=True)
    shown = env.screen.get("/deck/operator/items").json()
    assert not any("hidden_pct" in row for row in _rows(shown).values())


def test_a_screen_that_shows_the_other_machine_reads_the_record_as_it_is_written(two_accounts) -> None:
    env = two_accounts
    far = _written_from_both_machines(env)
    writers, payloads = _record(env.screen.get(f"/deck/operator/items/personal/{far}/record").json())
    assert {"company:ses_far", "operator@company"} <= writers
    assert any("estimate_head_pct" in payload for payload in payloads)


def test_what_the_other_machine_carries_here_to_read_keeps_every_account(two_accounts) -> None:
    env = two_accounts
    env.guard.configure(deck_show_other_machines=False)

    def carried(path: str) -> tuple[int, dict]:
        return env.client.portal.call(run_door, env.client.app, "GET", path, {"book": "personal"}, None, relayed_screen("company"))

    status, listed = carried("/deck/operator/items")
    assert status == 200 and _accounts_of(_rows(listed)[env.ids["far"]]) == {"work"}
    assert [book["accounts_read_at"] for book in listed["books"] if book["name"] == "personal"] == [RECEIVED_AT]
    status, here = env.client.portal.call(run_door, env.client.app, "GET", "/deck/operator/items", {"book": "personal", "here": "true"},
                                          None, relayed_screen("company"))
    assert status == 200 and _accounts_of(_rows(here)[env.ids["far"]]) == {"work"}
    status, outlook = carried("/deck/operator/outlook")
    assert status == 200 and _outlook_accounts(outlook) == ["personal", "work"]
    far = _written_from_both_machines(env)
    status, record = carried(f"/deck/operator/items/personal/{far}/record")
    writers, payloads = _record(record)
    assert status == 200 and {"company:ses_far", "operator@company"} <= writers
    assert any("estimate_head_pct" in payload for payload in payloads)


def test_the_list_of_this_machine_is_written_once_and_says_what_the_whole_read_says(two_accounts, monkeypatch) -> None:
    env = two_accounts
    env.guard.configure(deck_show_other_machines=False)
    whole = env.screen.get("/deck/operator/items").json()

    def read_back(*_arguments) -> None:
        raise AssertionError("the answer was read back from its JSON")

    async def written_by_the_framework(**_arguments) -> None:
        raise AssertionError("the framework wrote the answer too")

    written = []
    render = screen_route.ShownAnswer.render
    monkeypatch.setattr(screen_route, "without_other_accounts", read_back)
    monkeypatch.setattr(fastapi.routing, "serialize_response", written_by_the_framework)
    monkeypatch.setattr(screen_route.ShownAnswer, "render", lambda self, content: written.append(content) or render(self, content))
    here = env.screen.get("/deck/operator/items", params={"here": "true"})
    assert here.status_code == 200 and len(written) == 1
    assert here.json()["books"] == whole["books"]
    assert _accounts_of(_rows(here.json())[env.ids["project"]]) == {"personal"}


def test_a_difference_of_the_list_names_no_other_account_either(two_accounts) -> None:
    env = two_accounts
    env.guard.configure(deck_show_other_machines=False)
    picture = env.screen.get("/deck/operator/items", params={"here": "true"}).json()["picture"]
    written = env.screen.patch(f"/deck/operator/items/personal/{env.ids['far']}", json={"changes": {"next_step": "look"}})
    assert written.status_code == 200
    difference = env.screen.get("/deck/operator/items", params={"here": "true", "since": picture}).json()
    rows = _rows(difference)
    assert difference["since"] == picture and env.ids["far"] in rows
    assert all(_accounts_of(row) <= {"personal"} for row in rows.values())
    assert [book["accounts_read_at"] for book in difference["books"] if book["name"] == "personal"] == [None]


#: Every field of a row of the list and every field inside one, each by the path of its names (`[]` an entry of a list).
ROW_PATHS = frozenset("""
account_use account_use.estimate account_use.estimate[] account_use.estimate[].account account_use.estimate[].pct
account_use.estimate[].side account_use.left account_use.left[] account_use.left[].account account_use.left[].pct
account_use.left[].side account_use.spent account_use.spent[] account_use.spent[].account account_use.spent[].assumed
account_use.spent[].pct account_use.spent[].side accounts accounts.child accounts.head actual_children_pct
actual_head_pct actual_hours answer asked_words assignee book cancel_reason candidates candidates[] conclusion
counterpart_tab created_at deadline deadline_with deliverable derived_state description done_at done_check
done_condition done_evidence due due_follow due_follow.kind due_follow.target due_follow.title due_follows due_kind
estimate_basis estimate_basis.count estimate_basis.factor estimate_basis.first estimate_basis.group
estimate_children_pct estimate_head_pct estimate_hours estimate_read estimate_read.children
estimate_read.children.cost estimate_read.children.pct estimate_read.head estimate_read.head.cost
estimate_read.head.pct estimate_read.hours estimate_source estimate_why
for_whom health hold_reason id in_hand labels labels[] level
look_at look_at[] marks marks[] milestone_ids milestone_ids[] needs_human next_check next_step no_depends now_line
now_line.kind now_line.text now_state operator_waits operator_waits[] origin outcomes outcomes[] overview owner
parent_id permanent_key position progress progress.actual_pct progress.doing progress.done progress.estimate_pct
progress.projects progress.projects.done progress.projects.total progress.tasks progress.tasks.done progress.tasks.total
progress.todo progress.total progress.waiting purpose question_due rank recommendation request_text run run.at
run.blocker run.done_event_id run.seen run.stop run.stuck run_at since_last situation situation.level situation.why
situation.why[] source_id source_name start_actual start_planned started_by started_by.at started_by.item_id
started_by.kind started_by.title started_by.words state state_at theme_counts theme_counts.late theme_counts.open
theme_ids theme_ids[] title turn_kind unseen_reply updated_at wait_condition wait_until waiting_on why why.for_whom
why.for_whom_is_operator why.from_above why.from_above[] why.origin why.purpose work_path
""".split())
#: The names `screen_route._without_others` takes something from. The list is looked at only as deep as a row (`_list_shown`).
RULED_NAMES = frozenset({"accounts_read_at", "account_use", "accounts"})


def _paths(value, path: str = ""):
    if isinstance(value, dict):
        for name, part in value.items():
            inner = f"{path}.{name}" if path else name
            yield inner
            yield from _paths(part, inner)
    elif isinstance(value, list):
        for part in value:
            yield f"{path}[]"
            yield from _paths(part, f"{path}[]")


def _sample_books(name: str, folder: Path) -> list[dict]:
    """The books of the list as the screen's door composes them from the sample notebook of the loader `name`."""
    target = folder / f"{name}.sqlite3"
    assert runpy.run_path(str(HELPERS / name))["main"]([str(target), *ARGUMENTS[name]]) == 0
    with DeckDatabase.open(target) as database:
        books = [(BookDeclaration("personal", target, folder, None), database)]
        rows = deck_operator._book_pictures(books)[0]["items"]
        if name == "load_deck_sample.py":       # no sample fits a due day to anything or says what to look at
            dated = next(row["id"] for row in rows if row["level"] == "task" and row["due"] and row["state"] == "todo")
            item_service.update_item(database, OPERATOR_WRITER, dated, {"due_follows": "operator", "look_at": ["Notes: ~/notes.md"]})
        return json.loads(json.dumps(deck_operator._book_pictures(books)))


def test_the_list_loses_the_same_as_a_walk_of_every_object_and_a_new_field_of_a_row_is_looked_at_here(
        deck_env, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(sys, "path", list(sys.path))  # each loader puts the repository on the path for itself
    monkeypatch.setattr(tier_account_settings.TierTable, "for_tier", lambda *_: SimpleNamespace(parent="work", child="other"))
    paths: set[str] = set()
    lost: set[str] = set()
    for name in sorted(ARGUMENTS):
        answer = {"ok": True, "books": _sample_books(name, tmp_path), "agents": {"agent_a": "A"}}
        given = json.dumps(answer)
        paths.update(path for book in answer["books"] for row in book["items"] for path in _paths(row))
        for own in (set(), {"work"}):
            shown = screen_route._list_shown(answer, own)
            assert shown == without_other_accounts(given, own), (name, own)
            assert json.dumps(answer) == given, "what was given is not changed"
            lost.update(name for book in shown["books"] for row in book["items"] for name in row.get("hidden_pct", []))
    assert lost, "the samples hold amounts of an account that is taken out"
    assert paths == ROW_PATHS, (
        "the fields of a row moved: a field that says something by account deeper than the row itself would not be taken out "
        f"(`screen_route._list_shown`). new: {sorted(paths - ROW_PATHS)}  gone: {sorted(ROW_PATHS - paths)}")
    assert not {path for path in paths if "." in path and path.rsplit(".", 1)[1] in RULED_NAMES}


def test_a_row_that_loses_nothing_is_handed_on_as_it_is() -> None:
    share = {"side": "head", "pct": 0.1}
    plain = {"id": 1, "labels": ["a"], "account_use": {"estimate": [{**share, "account": "personal"}], "spent": [], "left": []},
             "accounts": {"head": "personal", "child": "personal"}}
    other = {"id": 2, "labels": ["b"], "account_use": {"estimate": [{**share, "account": "work"}], "spent": [], "left": []},
             "accounts": {"head": "work", "child": "personal"}}
    answer = {"books": [{"accounts_read_at": "2099-12-01", "items": [plain, other]}], "kinds": {"personal": "personal"}}
    shown = screen_route._list_shown(answer, {"personal"})
    items = shown["books"][0]["items"]
    assert items[0] is plain and items[1] is not other and shown["kinds"] is answer["kinds"]
    assert shown["books"][0]["accounts_read_at"] is None and answer["books"][0]["accounts_read_at"] == "2099-12-01"


def test_the_accounts_of_a_row_lose_their_name_and_a_share_of_no_known_account_stays() -> None:
    share = {"side": "head", "pct": 0.1}
    answer = {"item": {"accounts": {"head": "work", "child": "personal"},
                       "account_use": {"estimate": [{**share, "account": None}, {**share, "account": "work"}], "spent": [], "left": []}},
              "labels": [{"name": "work", "note": "a word of a text is not an account"}]}
    shown = without_other_accounts(json.dumps(answer), {"personal"})
    assert shown["item"]["accounts"] == {"head": None, "child": "personal"}
    assert shown["item"]["account_use"]["estimate"] == [{**share, "account": None}]
    assert shown["labels"] == answer["labels"]


def test_an_answer_is_taken_apart_once_however_many_values_it_holds() -> None:
    # the list of the screen is several megabytes: a second walk over its values costs more than composing it
    rows = [{"id": number, "title": "t", "look_at": ["a", "b", "c"], "accounts": {"head": "personal", "child": "work"}}
            for number in range(200)]
    raw = json.dumps({"books": [{"items": rows, "numbers": list(range(5000))}]})
    calls = 0

    def count(frame, event, _argument) -> None:
        nonlocal calls
        if event == "call" and frame.f_code.co_filename == screen_route.__file__:
            calls += 1

    before = sys.getprofile()
    sys.setprofile(count)
    try:
        shown = without_other_accounts(raw, {"personal"})
    finally:
        sys.setprofile(before)
    assert shown["books"][0]["items"][0]["accounts"] == {"head": "personal", "child": None}
    assert calls < 6 * len(rows)
