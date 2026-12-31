"""The accounts the screen is told of. This machine (`home`) runs on `personal` and knows another one (`company`) whose table gives the
tier of the Deck tabs `work`; a row last written by a tab of that machine is reckoned in `work`. A screen of a machine that shows no other
machine is told of no account but its own; what the other machine carries here to read is answered whole."""
from __future__ import annotations

import urllib.error
from types import SimpleNamespace

import pytest

from backend.accounts.tier_account_settings import tier_mark
from backend.deck.doors.open_books import database_of
from backend.deck.doors.screen_route import without_other_accounts
from backend.deck.relay.relay_door import run_door
from backend.deck.relay.relayed_caller import relayed_screen
from backend.deck.rules.peer_table import PeerTable
from backend.deck.service import item_service
from backend.deck.store import peer_account_tables
from backend.deck.store.book_declarations import read_declarations
from backend.peers import peer_call, peer_health
from backend.tests.deck.builders import tab
from backend.tests.deck.deck_env import DECK_TIER, DECK_TIER_ID, deck_env, make_tree  # noqa: F401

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


def test_a_screen_that_shows_the_other_machine_is_told_of_both_accounts(two_accounts) -> None:
    env = two_accounts
    listed = env.screen.get("/deck/operator/items").json()
    assert _accounts_of(_rows(listed)[env.ids["far"]]) == {"work"}
    assert _accounts_of(_rows(listed)[env.ids["project"]]) == {"personal", "work"}
    assert [book["accounts_read_at"] for book in listed["books"] if book["name"] == "personal"] == [RECEIVED_AT]
    assert _outlook_accounts(env.screen.get("/deck/operator/outlook").json()) == ["personal", "work"]


def test_what_the_other_machine_carries_here_to_read_keeps_every_account(two_accounts) -> None:
    env = two_accounts
    env.guard.configure(deck_show_other_machines=False)

    def carried(path: str) -> tuple[int, dict]:
        return env.client.portal.call(run_door, env.client.app, "GET", path, {"book": "personal"}, None, relayed_screen("company"))

    status, listed = carried("/deck/operator/items")
    assert status == 200 and _accounts_of(_rows(listed)[env.ids["far"]]) == {"work"}
    assert [book["accounts_read_at"] for book in listed["books"] if book["name"] == "personal"] == [RECEIVED_AT]
    status, outlook = carried("/deck/operator/outlook")
    assert status == 200 and _outlook_accounts(outlook) == ["personal", "work"]


def test_the_accounts_of_a_row_lose_their_name_and_a_share_of_no_known_account_stays() -> None:
    share = {"side": "head", "pct": 0.1}
    answer = {"item": {"accounts": {"head": "work", "child": "personal"},
                       "account_use": {"estimate": [{**share, "account": None}, {**share, "account": "work"}], "spent": [], "left": []}},
              "labels": [{"name": "work", "note": "a word of a text is not an account"}]}
    shown = without_other_accounts(answer, {"personal"})
    assert shown["item"]["accounts"] == {"head": None, "child": "personal"}
    assert shown["item"]["account_use"]["estimate"] == [{**share, "account": None}]
    assert shown["labels"] == answer["labels"]
