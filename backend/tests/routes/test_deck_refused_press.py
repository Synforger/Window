"""A press of the operator's to pass a proposal (or one entry) that is refused: the refused rows keep a line, the tab that put the proposal forward is told the words
of the screen once until the row is mended, and `tabs deck proposals` says the same under the entry."""
from __future__ import annotations

import sqlite3

from backend.cli import deck_text
from backend.deck.doors import notice_sender
from backend.tests.deck.builders import ESTIMATES
from backend.tests.deck.deck_env import deck_env, made_unreadable, make_tree, wait_for  # noqa: F401

SUMMARY = "puts the map screen forward"
TEXTS = {"reason": "asked for a map", "summary": SUMMARY, "context": "the operator: we need a map", "since_last": "last", "now_state": "now", "if_passed": "then"}


def _bundle(env, *titles: str) -> dict:
    """A proposal of `ses_deck` with a row for each title. → as "your turn" gives it, with its entries by title."""
    ids = make_tree(env)
    for title in titles:
        put = env.client.post("/deck/proposals/personal/rows", json={"tab": "ses_deck", "proposal": "map", **TEXTS, "fields": {
            **ESTIMATES, "level": "task", "no_depends": True, "parent_id": ids["project"], "title": title, "assignee": "me", "owner": "me",
            "due": "2099-12-10", "done_condition": "it works"}})
        assert put.status_code == 200, put.text
    (bundle,) = env.screen.get("/deck/operator/your-turn").json()["proposals"]
    return {**bundle, "by_title": {entry["item"]["title"]: entry for entry in bundle["entries"]}}


def _press(env, bundle: dict, title: str | None = None):
    """Press "Pass" on the whole proposal, or on the entry of `title`."""
    door = f"/deck/operator/proposals/personal/{bundle['id']}"
    return env.screen.post(f"{door}/decide" if title is None else f"{door}/entries/{bundle['by_title'][title]['id']}/confirm", json={})


def _told(env) -> list[tuple[str, str]]:
    assert wait_for(lambda: not notice_sender._tasks)
    return [(tab, text) for tab, text in env.typed if 'kind="refused"' in text]


def _lines(env, bundle: dict, title: str) -> list[dict]:
    item = bundle["by_title"][title]["item"]["id"]
    return [line for line in env.screen.get(f"/deck/operator/items/personal/{item}/record").json()["events"] if line["kind"] == "refused"]


def _why(response, title: str) -> str:
    code = next(code for code in response.json()["detail"]["params"]["codes"] if code.startswith("invalid_date"))
    return f"『{title}』は 条件が合わない ({code}) なので確定できません"


def test_a_refused_press_is_kept_on_the_refused_row_and_the_tab_is_told_the_words_of_the_screen(deck_env):
    bundle = _bundle(deck_env, "Fine", "Bare")
    made_unreadable(deck_env, "Bare")
    refused = _press(deck_env, bundle)
    assert refused.status_code == 400 and refused.json()["detail"]["params"]["told_tab"] is True, refused.text
    why = _why(refused, "Bare")
    ((tab, text),) = _told(deck_env)
    assert tab == "ses_deck"
    assert f"操作者が提案『{SUMMARY}』を通そうとして、 断られました" in text
    assert f"1 項目が確定できません\n{why}" in text and "直して出し直してください" in text and "tabs deck proposals --book personal" in text
    (line,) = _lines(deck_env, bundle, "Bare")
    assert (line["writer_kind"], line["payload"]["why"], line["payload"]["proposal"]) == ("human", why, "map")
    assert line["payload"]["entry"] == bundle["by_title"]["Bare"]["id"] and _lines(deck_env, bundle, "Fine") == []
    listed = deck_env.client.get("/deck/proposals", params={"tab": "ses_deck"}).json()
    entries = {entry["item"]["title"]: entry for entry in listed["proposals"][0]["entries"]}
    assert entries["Bare"]["refused"] == {"at": line["at"], "why": why} and "refused" not in entries["Fine"]
    assert f"操作者が押して断られた {line['at']}: {why}" in deck_text.proposals_text(listed)
    assert [entry["item"]["state"] for entry in listed["proposals"][0]["entries"]] == ["provisional", "provisional"]


def test_the_same_refusal_is_told_once_until_the_row_is_mended(deck_env):
    bundle = _bundle(deck_env, "Bare")
    made_unreadable(deck_env, "Bare")
    first, second = _press(deck_env, bundle), _press(deck_env, bundle)
    assert [answer.json()["detail"]["params"]["told_tab"] for answer in (first, second)] == [True, True]
    assert len(_told(deck_env)) == 1 and len(_lines(deck_env, bundle, "Bare")) == 2
    with sqlite3.connect(deck_env.root / "state" / "personal.sqlite") as connection:
        connection.execute("UPDATE items SET title = 'Still bare' WHERE title = 'Bare'")
    assert _press(deck_env, bundle).status_code == 400
    texts = [text for _, text in _told(deck_env)]
    assert len(texts) == 2 and "『Still bare』" in texts[1]


def test_a_press_on_one_entry_is_told_as_the_entry_says_it_and_a_press_on_no_proposal_tells_nobody(deck_env):
    bundle = _bundle(deck_env, "Bare")
    made_unreadable(deck_env, "Bare")
    refused = _press(deck_env, bundle, "Bare")
    ((_, text),) = _told(deck_env)
    assert _why(refused, "Bare") in text and "項目が確定できません" not in text
    missing = deck_env.screen.post("/deck/operator/proposals/personal/999/decide", json={})
    assert missing.status_code == 404 and "told_tab" not in missing.json()["detail"]["params"] and len(_told(deck_env)) == 1


def test_a_tab_that_may_not_read_the_book_is_told_the_rows_by_number(deck_env, monkeypatch):
    bundle = _bundle(deck_env, "Bare")
    made_unreadable(deck_env, "Bare")

    async def nothing_readable(caller):
        return []

    monkeypatch.setattr("backend.deck.doors.refused_press.readable_books", nothing_readable)
    _press(deck_env, bundle)
    ((_, text),) = _told(deck_env)
    assert f"『#{bundle['by_title']['Bare']['item']['id']}』" in text and "『Bare』" not in text


def test_a_refusal_that_cannot_be_kept_is_still_answered_as_the_refusal(deck_env, monkeypatch):
    bundle = _bundle(deck_env, "Bare")
    made_unreadable(deck_env, "Bare")

    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr("backend.deck.service.refused_press_service.record", broken)
    refused = _press(deck_env, bundle)
    assert refused.status_code == 400 and "told_tab" not in refused.json()["detail"]["params"]
    assert _told(deck_env) == []
