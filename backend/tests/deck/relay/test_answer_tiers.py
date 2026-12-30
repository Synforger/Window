"""A tab reads the rows and the records of a book without the names of the tiers it may not be shown: a tier that is only on the other machine, and one whose folder the
guard says it may not read. The tab of the other machine reads the same rows with its own tiers named, and those the machine of the book vouches for; the rows keep the ids."""
from __future__ import annotations

import json

import pytest

from backend.deck.doors import tier_sight
from backend.deck.doors.tier_mask import HIDDEN_TIER
from backend.tests.deck.builders import ESTIMATES
from backend.tests.deck.deck_env import AGENT, CLIENT_TIER, COMPANY_TIER, DECK_TIER, DECK_TIER_ID, deck_env, make_tree  # noqa: F401
from backend.tests.deck.relay.two_machines import machines  # noqa: F401

FIRM_TIER = "tiers/Firm/tiers/Acme"
FIRM = f"{AGENT}:{FIRM_TIER}"
HOME_ONLY = "tiers/Garden"
READS = ("items/personal/{task}", "items/personal/{task}/record", "items?state=all", "mine", "order", "review", "proposals", "notices")


@pytest.fixture
def firm(machines, monkeypatch):
    """A row of the book `home` keeps, made at home by `ses_deck`, worked by `ses_firm` (a tier only the company's machine has) and by a tier only home has. → its ids."""
    two = machines.machines
    (two.agent_folders["company"] / FIRM_TIER).mkdir(parents=True)
    (two.agent_folders["home"] / HOME_ONLY).mkdir(parents=True)
    two.split(company={"ses_firm": FIRM_TIER, "ses_over": COMPANY_TIER}, home={"ses_deck": DECK_TIER, "ses_client": CLIENT_TIER, "ses_garden": HOME_ONLY})
    two.use("home")
    ids = make_tree(machines)
    made = machines.client.post("/deck/items", json={"tab": "ses_garden", "book": "personal", "fields": {
        "level": "task", "no_depends": True, "parent_id": ids["project"], "title": "Handed over", "assignee": f"{AGENT}:{HOME_ONLY}", "done_condition": "it works",
        "start_planned": "2099-12-01", "due": "2099-12-20", **ESTIMATES}})
    assert made.status_code == 200
    two.use("company")
    row = made.json()["item"]["id"]
    taken = machines.client.patch(f"/deck/items/personal/{row}", json={"tab": "ses_firm", "changes": {"assignee": "me", "next_step": "look"}})
    assert taken.status_code == 200 and taken.json()["item"]["assignee"] == FIRM
    assert machines.client.post(f"/deck/items/personal/{row}/work", json={"tab": "ses_firm"}).status_code == 200
    machines.ids = {**ids, "task": row}
    return machines


def _asked_about(env, folder: str) -> int:
    """How many times the guard was asked whether a tab may read `folder`."""
    return [call["flags"]["--covers-place"] for call in env.guard.calls("covers")].count(folder)


def _read(env, tab: str, path: str) -> str:
    answer = env.client.get("/deck/" + path.format(**env.ids), params={"tab": tab, **({"state": "all"} if "state=all" in path else {})})
    assert answer.status_code == 200, (path, answer.text)
    return json.dumps(answer.json(), ensure_ascii=False)


def test_a_tab_reads_no_name_of_a_tier_that_is_only_on_the_other_machine(firm):
    firm.machines.use("home")
    read = {path: _read(firm, "ses_deck", path) for path in READS}
    assert [path for path, text in read.items() if "Firm" in text or "Acme" in text] == []
    row = firm.client.get(f"/deck/items/personal/{firm.ids['task']}", params={"tab": "ses_deck"}).json()["item"]
    assert (row["assignee"], row["work_path"], row["next_step"]) == (HIDDEN_TIER, HIDDEN_TIER, "look")
    record = firm.client.get(f"/deck/items/personal/{firm.ids['task']}/record", params={"tab": "ses_deck"}).json()["events"]
    assert HIDDEN_TIER in {event["payload"].get("by_tier") for event in record}
    assert {"from": f"{AGENT}:{HOME_ONLY}", "to": HIDDEN_TIER} in [event["payload"].get("assignee") for event in record]
    written = firm.client.patch(f"/deck/items/personal/{firm.ids['task']}", json={"tab": "ses_deck", "changes": {"next_step": "wait"}})
    assert "Firm" not in written.text


def test_the_tab_of_the_other_machine_reads_its_own_tiers_and_those_the_machine_of_the_book_vouches_for(firm):
    record = _read(firm, "ses_firm", "items/personal/{task}/record")
    assert FIRM in record and f"{AGENT}:{HOME_ONLY}" in record and HIDDEN_TIER not in record and "tiers_outside_boundaries" not in record
    listed = _read(firm, "ses_over", "items?state=all")
    assert FIRM in listed and DECK_TIER_ID in listed and HIDDEN_TIER not in listed and "tiers_outside_boundaries" not in listed


def test_a_tier_inside_a_boundary_of_the_machine_of_the_book_is_not_vouched_for(firm):
    firm.guard.answer(covers={"bounded": [str(firm.machines.agent_folders["home"] / HOME_ONLY)]})
    record = _read(firm, "ses_firm", "items/personal/{task}/record")
    assert HOME_ONLY not in record and HIDDEN_TIER in record and FIRM in record


def test_the_screen_of_the_operator_reads_every_tier(firm):
    firm.machines.use("home")
    shown = firm.screen.get(f"/deck/operator/items/personal/{firm.ids['task']}/record")
    assert shown.status_code == 200 and FIRM in shown.text and HIDDEN_TIER not in shown.text


def test_the_rows_keep_the_tier_so_the_tier_still_holds_its_row(firm):
    held = firm.client.get("/deck/mine", params={"tab": "ses_firm"}).json()
    assert [row["id"] for row in held["items"]] == [firm.ids["task"]] and held["tier"] == FIRM


def test_a_tier_of_this_machine_is_hidden_when_the_guard_says_the_tab_may_not_read_its_folder_and_the_guard_is_asked_once(deck_env):
    ids = make_tree(deck_env)
    path = f"/deck/items/personal/{ids['task']}"
    folder = str(deck_env.root / "tier-folders" / DECK_TIER)
    assert deck_env.client.get(path, params={"tab": "ses_client"}).json()["item"]["assignee"] == DECK_TIER_ID
    tier_sight.forget_all()
    deck_env.guard.answer(covers={"unreadable": {"conv-ses_client": [folder]}})
    asked = _asked_about(deck_env, folder)
    assert [deck_env.client.get(path, params={"tab": "ses_client"}).json()["item"]["assignee"] for _ in range(2)] == [HIDDEN_TIER] * 2
    assert _asked_about(deck_env, folder) == asked + 1


def test_a_tab_is_shown_its_own_tier_and_those_above_it_without_asking(deck_env):
    ids = make_tree(deck_env)
    folder = str(deck_env.root / "tier-folders" / DECK_TIER)
    deck_env.guard.answer(covers={"unreadable": {"conv-ses_deck": [folder]}})
    assert deck_env.client.get(f"/deck/items/personal/{ids['task']}", params={"tab": "ses_deck"}).json()["item"]["assignee"] == DECK_TIER_ID
    assert _asked_about(deck_env, folder) == 0
