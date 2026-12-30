"""The tiers an answer names are found where the client writes them (the holder, the writer's tier, the two sides of a change, the folder of a row) and hidden
there, and a sentence, a tab's id and any other text with a colon stay as they are."""
from __future__ import annotations

from backend.deck.doors.tier_id import party_in_log
from backend.deck.doors.tier_mask import HIDDEN_TIER, tiers_named, with_tiers_hidden

FIRM = "agent_a:tiers/Firm/tiers/Some Client"
OWN = "agent_a:tiers/AP"
ANSWER = {
    "item": {"assignee": FIRM, "owner": OWN, "work_path": "tiers/Firm/tiers/Some Client/work/12-x/", "title": f"{OWN} asks", "waiting_on": OWN},
    "events": [{"writer_id": "company:ses_1", "at": "2026-12-30T11:43:01+00:00", "payload": {"by_tier": FIRM, "what": f"{FIRM} wrote"}},
               {"payload": {"assignee": {"from": OWN, "to": FIRM}, "title": {"from": "a", "to": "b"}}},
               {"payload": {"by_tier": "agent_b:normal", "work_path": {"from": None, "to": "tiers/Other/work/3-y"}}}],
    "told": [FIRM, "ses_2"], "count": 3}


def test_the_tiers_are_found_in_the_fields_the_client_writes_and_a_path_belongs_to_the_agent_beside_it():
    assert tiers_named(ANSWER, "agent_a") == {FIRM, OWN, "agent_b:normal", "agent_b:tiers/Other"}
    assert tiers_named({"work_path": "tiers/Alone/work/1-z"}, "agent_c") == {"agent_c:tiers/Alone"}


def test_only_the_hidden_tiers_are_replaced_and_every_other_text_stays():
    shown = with_tiers_hidden(ANSWER, "agent_a", {FIRM, "agent_b:tiers/Other"})
    assert shown["item"] == {**ANSWER["item"], "assignee": HIDDEN_TIER, "work_path": HIDDEN_TIER}
    assert shown["events"][0] == {**ANSWER["events"][0], "payload": {"by_tier": HIDDEN_TIER, "what": f"{FIRM} wrote"}}
    assert shown["events"][1]["payload"] == {"assignee": {"from": OWN, "to": HIDDEN_TIER}, "title": {"from": "a", "to": "b"}}
    assert shown["events"][2]["payload"] == {"by_tier": "agent_b:normal", "work_path": {"from": None, "to": HIDDEN_TIER}}
    assert shown["told"] == [HIDDEN_TIER, "ses_2"] and shown["count"] == 3


def test_a_line_of_the_log_names_a_tab_and_never_a_tier():
    assert [party_in_log(party) for party in (FIRM, "agent_a:normal", "ses_1", "company:ses_1", None)] == ["a tier", "a tier", "ses_1", "company:ses_1", None]
