"""The conversation of a row or a proposal of a book the other machine keeps is found and opened on this machine, where the screen is: the tab of this machine that the row names (`<this machine>:<tab>`),
else the head tab of the tier that holds it here (a row above the tasks: of its own owner first). Nothing is carried to the keeper and nothing is written in the book."""
from __future__ import annotations

from backend._common.state import SessionDef
from backend.tests.deck.builders import ESTIMATES, asked_form
from backend.tests.deck.deck_env import AGENT, CLIENT_TIER_ID, DECK_TIER, deck_env, make_tree  # noqa: F401
from backend.tests.deck.relay.two_machines import machines  # noqa: F401

TEXTS = {"reason": "the map is missing", "summary": "puts the map screen under the project", "context": "the operator: we need a map", "since_last": "last", "now_state": "now", "if_passed": "then"}


def _question(env, counterpart: str) -> int:
    """A question of the operator's in the book the other machine keeps, on a task held by the Deck tier, with `counterpart` as its tab."""
    task = make_tree(env)["task"]
    asked = env.client.post(f"/deck/items/personal/{task}/ask", json={
        "tab": "ses_deck", "question": "Which one?", "recommendation": "a", "candidates": ["a", "b"], "due": "2099-12-01", **asked_form(["a", "b"])})
    assert asked.status_code == 200, asked.text
    moved = env.screen.patch(f"/deck/operator/items/personal/{task}", json={"changes": {"counterpart_tab": counterpart}})
    assert moved.status_code == 200, moved.text
    return task


def _counterpart_at_home(env, row: int) -> str | None:
    env.machines.use("home")
    try:
        books = env.screen.get("/deck/operator/items").json()["books"]
    finally:
        env.machines.use("company")
    return next(item["counterpart_tab"] for book in books for item in book["items"] if item["id"] == row)


def test_a_row_the_tab_of_this_machine_asked_opens_that_tab_and_one_a_tab_of_the_other_machine_asked_opens_the_head_tab_of_its_tier_here(machines):
    ours = _question(machines, "company:ses_client")
    answer = machines.screen.post(f"/deck/operator/items/personal/{ours}/conversation")
    assert answer.status_code == 200 and (answer.json()["tab"], answer.json()["taken_over"]) == ("ses_client", False)
    theirs = _question(machines, "home:ses_far_away")
    answer = machines.screen.post(f"/deck/operator/items/personal/{theirs}/conversation")
    assert answer.status_code == 200 and (answer.json()["tab"], answer.json()["taken_over"]) == ("ses_deck", False)
    assert machines.machines.woken == ["ses_client", "ses_deck"]
    assert _counterpart_at_home(machines, theirs) == "home:ses_far_away", "nothing is written in the book"


def test_a_project_of_that_book_opens_the_tab_of_its_own_owner_before_that_of_the_theme_above_it(machines):
    ids = make_tree(machines)
    for row, changes in ((ids["goal"], {"owner": CLIENT_TIER_ID}), (ids["project"], {"counterpart_tab": None})):
        moved = machines.screen.patch(f"/deck/operator/items/personal/{row}", json={"changes": changes})
        assert moved.status_code == 200, moved.text
    answer = machines.screen.post(f"/deck/operator/items/personal/{ids['project']}/conversation")
    assert answer.status_code == 200, answer.text
    assert (answer.json()["tab"], answer.json()["taken_over"]) == ("ses_deck", False)
    assert machines.machines.woken == ["ses_deck"]


def test_the_words_written_in_the_sheet_go_to_the_same_tab_as_the_operators_words(machines):
    ours = _question(machines, "company:ses_client")
    sent = machines.screen.post(f"/deck/operator/items/personal/{ours}/message", json={"text": " 先にこちらを見てください "})
    assert sent.status_code == 200 and sent.json()["tab"] == "ses_client"
    machines.machines.flush()
    tab, text = machines.typed[-1]
    assert tab == "ses_client" and "<operator-said>\n先にこちらを見てください\n</operator-said>" in text and f"tabs deck show {ours} --book personal" in text
    theirs = _question(machines, "home:ses_far_away")
    assert machines.screen.post(f"/deck/operator/items/personal/{theirs}/message", json={"text": "進めてください"}).json()["tab"] == "ses_deck"
    machines.machines.flush()
    assert machines.screen.post(f"/deck/operator/items/personal/{ours}/message", json={"text": "  "}).json()["detail"]["code"] == "deck_message_empty"
    assert machines.screen.post("/deck/operator/items/personal/999/message", json={"text": "x"}).json()["detail"]["code"] == "deck_row_gone"


def test_a_proposal_of_that_book_opens_the_tab_that_put_it_forward_or_the_tab_of_its_tier(machines):
    ids = make_tree(machines)
    put = machines.client.post("/deck/proposals/personal/rows", json={"tab": "ses_deck", "proposal": "map", **TEXTS, "fields": {**ESTIMATES, 
        "level": "task", "no_depends": True, "parent_id": ids["project"], "title": "map screen", "assignee": "me", "owner": "me", "due": "2099-12-10", "done_condition": "it works"}})
    assert put.status_code == 200, put.text
    proposal = put.json()["proposal"]
    answer = machines.screen.post(f"/deck/operator/proposals/personal/{proposal}/conversation")
    assert answer.status_code == 200 and answer.json()["tab"] == "ses_deck"
    machines.tabs.pop("ses_deck")
    machines.tabs["ses_deck2"] = SessionDef(id="ses_deck2", agent_id=AGENT, title="deck 2", created_at=0, tier=DECK_TIER)
    gone = machines.screen.post(f"/deck/operator/proposals/personal/{proposal}/conversation")
    assert gone.status_code == 200 and gone.json()["tab"] == "ses_deck2"
    assert machines.screen.post("/deck/operator/proposals/personal/999/conversation").json()["detail"]["code"] == "deck_not_found"


def test_a_machine_that_does_not_answer_leaves_the_conversation_unopened(machines):
    ours = _question(machines, "company:ses_client")
    machines.machines.down.add("home")
    refused = machines.screen.post(f"/deck/operator/items/personal/{ours}/conversation")
    assert (refused.status_code, refused.json()["detail"]["code"]) == (503, "deck_book_unreachable") and machines.machines.woken == []
