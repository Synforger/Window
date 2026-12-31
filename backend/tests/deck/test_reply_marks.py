"""The mark of a reply: an answer of a tab to words sent from a row is marked on the row, in the list and in "your turn", until the operator's screen says it showed it;
words typed in a chat are never marked, and an old book comes up with no mark."""
from __future__ import annotations

import sqlite3

from backend.deck.store.migration_list import MIGRATIONS
from backend.deck.store.migration_steps import step_034_talk_seen
from backend.deck.store.migrations import apply_migrations
from backend.tests.deck.deck_env import deck_env, make_do, make_tree  # noqa: F401
from backend.tests.deck.talk_env import records, said, settle, stop, user  # noqa: F401


def _task(env) -> int:
    """A task of a tab, whose words go to the tab `ses_client`."""
    task = make_tree(env)["task"]
    assert env.screen.patch(f"/deck/operator/items/personal/{task}", json={"changes": {"counterpart_tab": "ses_client"}}).status_code == 200
    return task


def _answered_words(env, records, row: int, words: str = "what is this about", reply: str = "it is the map") -> int:
    """Words sent from the sheet of `row` and answered by the tab. → the talk."""
    records.open("ses_client")
    sent = env.screen.post(f"/deck/operator/items/personal/{row}/message", json={"text": words})
    assert sent.status_code == 200, sent.text
    settle(env)
    typed = next(text for _, text in reversed(env.typed) if "<operator-said>" in text)
    records.write("ses_client", user(typed), said(reply))
    stop(env, "ses_client", reply)
    return sent.json()["talk"]


def _listed(env, row: int) -> bool:
    """Whether the list of the screen marks `row`."""
    books = env.screen.get("/deck/operator/items").json()["books"]
    return next(item["unseen_reply"] for book in books if book["name"] == "personal" for item in book["items"] if item["id"] == row)


def _turn(env) -> dict:
    return env.screen.get("/deck/operator/your-turn").json()


def _seen(env, row: int, *talks: int):
    done = env.screen.post(f"/deck/operator/items/personal/{row}/talks/seen", json={"talks": list(talks)})
    assert done.status_code == 200, done.text
    return done.json()


def test_a_reply_is_marked_and_seeing_it_takes_the_mark_off_at_the_next_read(deck_env, records):
    row = _task(deck_env)
    # read before there is an answer, so that the pictures kept for the screen are there to be made again
    assert _listed(deck_env, row) is False and _turn(deck_env)["replies"] == []
    talk = _answered_words(deck_env, records, row)
    assert _listed(deck_env, row) is True
    (line,) = _turn(deck_env)["replies"]
    assert (line["item"]["id"], line["item"]["unseen_reply"], line["talk"], line["writer_id"]) == (row, True, talk, "ses_client") and line["at"]
    assert _turn(deck_env)["count"] == 0
    assert deck_env.screen.get(f"/deck/operator/items/personal/{row}/talks").json()["talks"][0]["unseen"] is True
    assert _seen(deck_env, row, talk) == {"ok": True, "seen": 1}
    assert _listed(deck_env, row) is False and _turn(deck_env)["replies"] == []
    assert deck_env.screen.get(f"/deck/operator/items/personal/{row}/talks").json()["talks"][0]["unseen"] is False
    assert _seen(deck_env, row, talk) == {"ok": True, "seen": 0}


def test_only_the_replies_the_screen_names_for_that_row_are_seen(deck_env, records):
    row = _task(deck_env)
    first = _answered_words(deck_env, records, row, "first")
    second = _answered_words(deck_env, records, row, "second")
    assert _seen(deck_env, row + 1000, first, second) == {"ok": True, "seen": 0}
    assert _seen(deck_env, row, first) == {"ok": True, "seen": 1}
    assert _listed(deck_env, row) is True and [line["talk"] for line in _turn(deck_env)["replies"]] == [second]


def test_a_row_of_your_turn_is_marked_itself_and_has_no_line_of_its_own(deck_env, records):
    project = make_tree(deck_env)["project"]
    do = make_do(deck_env, project)
    assert deck_env.screen.patch(f"/deck/operator/items/personal/{do}", json={"changes": {"counterpart_tab": "ses_client"}}).status_code == 200
    _answered_words(deck_env, records, do)
    turn = _turn(deck_env)
    assert [(entry["item"]["id"], entry["item"]["unseen_reply"]) for entry in turn["open"]] == [(do, True)] and turn["replies"] == []


def test_words_typed_in_a_chat_are_not_marked_when_they_are_answered(deck_env, records):
    row = _task(deck_env)
    records.open("ses_client")
    records.write("ses_client", user("about the map"))
    kept = deck_env.screen.post(f"/deck/operator/items/personal/{row}/talks", json={"text": "about the map", "tab": "ses_client"})
    assert kept.status_code == 200, kept.text
    settle(deck_env)
    records.write("ses_client", said("here it is"))
    stop(deck_env, "ses_client", "here it is")
    (talk,) = deck_env.screen.get(f"/deck/operator/items/personal/{row}/talks").json()["talks"]
    assert (talk["via"], talk["state"], talk["unseen"]) == ("chat", "answered", False)
    assert _listed(deck_env, row) is False and _turn(deck_env)["replies"] == []


def test_the_answers_an_old_book_holds_count_as_seen():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    apply_migrations(connection, MIGRATIONS[:MIGRATIONS.index(step_034_talk_seen.STEP)], "2026-01-01T00:00:00+00:00")
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("INSERT INTO talks (item_id, words, sent_at, via, tab, state, reply, replied_at) VALUES (1, 'a', 't0', 'sheet', 'x', 'answered', 'r', 't1'), "
                       "(1, 'b', 't0', 'sheet', 'x', 'waiting', NULL, NULL)")
    connection.commit()
    apply_migrations(connection, MIGRATIONS, "2026-01-02T00:00:00+00:00")
    assert [(row["state"], row["seen_at"]) for row in connection.execute("SELECT state, seen_at FROM talks ORDER BY id")] == [("answered", "t1"), ("waiting", None)]
