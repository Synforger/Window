"""Why a row is in the run is kept on the line that put it in and read back the same by the screen and by `show`: the operator's press, their words
(as the backend read them, never the text a tab wrote), a row they gave on the screen, or a row another needs first. The notice to the holder names
the rows apart by that and holds none of the words."""
from __future__ import annotations

import json
import re

import pytest

from backend.cli import deck_text
from backend.deck.doors import notice_sender, operator_words, request_check
from backend.deck.rules import run_reason
from backend.tests.deck.deck_env import CLIENT_TIER_ID, deck_env, make_tree, wait_for  # noqa: F401
from backend.tests.deck.test_run_add import add, made, rows_of, told
from backend.tests.deck.test_run_door import press

SAID_AT = "2020-01-01T00:00:00Z"
TAB_TEXT = "Sweep the whole shed, as the tab words it"
CLOCK = r"\d+/\d+ \d\d:\d\d"


@pytest.fixture
def conversation(tmp_path, monkeypatch) -> None:
    """The record of every tab holds `go ahead` (what `--operator-said` reads in the tests), typed at `SAID_AT`."""
    path = tmp_path / "conversation.jsonl"
    row = {"type": "user", "origin": {"kind": "human"}, "timestamp": SAID_AT, "message": {"role": "user", "content": "[voice] go ahead"}}
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    monkeypatch.setattr(operator_words, "jsonl_path_for_session", lambda tab_id: path)
    monkeypatch.setattr(request_check, "head_records", lambda tab_id: [path])


def shown(env, item: int) -> str:
    """What `tabs deck show` prints for the row."""
    return deck_text.one_text(env.client.get(f"/deck/items/personal/{item}", params={"tab": "ses_deck"}).json())


def take_up(env, item: int) -> None:
    answer = env.client.post(f"/deck/items/personal/{item}/start", json={"tab": "ses_deck", "session_id": "conv-ses_deck"})
    assert answer.status_code == 200, answer.text


def test_a_press_is_read_as_pressed_on_the_screen(deck_env):
    item = made(deck_env, make_tree(deck_env)["project"], "Pressed", by_operator=True)

    press(deck_env, item)

    row = rows_of(deck_env)[item]
    assert row["started_by"] == {"kind": "screen", "at": row["run_at"], "words": None, "item_id": None, "title": None}
    assert re.search(rf"始まったきっかけ: 画面で押した \({CLOCK}\)", shown(deck_env, item))


def test_the_words_a_run_carries_are_read_with_when_they_were_said_and_stay_out_of_the_notice(deck_env, conversation):
    item = made(deck_env, make_tree(deck_env)["project"], "Asked of the client tier", assignee=CLIENT_TIER_ID)
    assert wait_for(lambda: not notice_sender._tasks)
    deck_env.typed.clear()

    assert add(deck_env, item, operator_said=True).json()["started"] == [item]

    row = rows_of(deck_env)[item]
    assert row["started_by"] == {"kind": "talk", "at": SAID_AT, "words": "go ahead", "item_id": None, "title": None}
    assert row["asked_words"] is None, "the words that started it are not the words it was asked in"
    assert re.search(rf"始まったきっかけ: 会話の頼み \({CLOCK}\)『go ahead』", shown(deck_env, item))
    assert wait_for(lambda: not notice_sender._tasks)
    (_, text), = told(deck_env, "run_start")
    assert f"会話の頼みで実行中に入った行です (帳面 personal): #{item}" in text and "go ahead" not in text


def test_a_row_made_on_the_operators_words_keeps_them_and_never_shows_the_tabs_text_as_theirs(deck_env, conversation):
    item = made(deck_env, make_tree(deck_env)["project"], "Made on their words", operator_said=True, fields={"request_text": TAB_TEXT})

    take_up(deck_env, item)

    row = rows_of(deck_env)[item]
    assert (row["asked_words"], row["started_by"]) == ("go ahead", None), "the words it was made on do not put it in"
    assert add(deck_env, item, operator_said=True).json()["started"] == [item]
    row = rows_of(deck_env)[item]
    assert (row["started_by"]["kind"], row["started_by"]["words"], row["started_by"]["at"]) == ("talk", "go ahead", SAID_AT)
    text = shown(deck_env, item)
    assert "頼まれた言葉: go ahead" in text and f"タブが書いた元の文: {TAB_TEXT}" in text and "request_text" not in text


def test_the_words_found_for_a_request_are_the_asked_words_and_do_not_put_the_row_in(deck_env, conversation):
    item = made(deck_env, make_tree(deck_env)["project"], "Found", fields={"request_text": "go ahead"})

    take_up(deck_env, item)

    row = rows_of(deck_env)[item]
    assert (row["asked_words"], row["started_by"]) == ("go ahead", None)


def test_a_row_given_on_the_screen_and_put_in_with_no_words_is_read_as_given(deck_env):
    item = made(deck_env, make_tree(deck_env)["project"], "Given", by_operator=True)

    assert add(deck_env, item).json()["started"] == [item]

    row = rows_of(deck_env)[item]
    assert row["started_by"]["kind"] == "given" and row["started_by"]["at"] and row["asked_words"] is None
    assert re.search(rf"始まったきっかけ: 画面で渡した行 \({CLOCK}\)", shown(deck_env, item))


def test_a_row_needed_first_names_the_row_that_needs_it(deck_env):
    project = make_tree(deck_env)["project"]
    first = made(deck_env, project, "Sand the boards")
    between = made(deck_env, project, "Cut the boards", needs=(first,))
    asked = made(deck_env, project, "Build the shelf", needs=(between,), by_operator=True)

    assert add(deck_env, asked, between, first).json()["started"] == [asked, between, first]

    rows = rows_of(deck_env)
    assert rows[first]["started_by"] == {"kind": "needed", "at": None, "words": None, "item_id": between, "title": "Cut the boards"}
    assert rows[between]["started_by"]["item_id"] == asked
    assert "始まったきっかけ: 『Cut the boards』に先に要る" in shown(deck_env, first)


def test_a_text_the_backend_did_not_read_the_operator_say_is_neither_their_words_nor_a_reason(deck_env):
    item = made(deck_env, make_tree(deck_env)["project"], "Only the tab's text", fields={"request_text": TAB_TEXT})

    row = rows_of(deck_env)[item]

    assert row["asked_words"] is None and row["started_by"] is None
    assert "頼まれた言葉" not in shown(deck_env, item)


def test_a_line_written_before_the_reason_was_kept_is_read_as_no_record():
    found = run_reason.shown_reason(None, "2026-01-01T00:00:00+00:00", {}.get)

    assert found == {"kind": "unknown", "at": None, "words": None, "item_id": None, "title": None}
    assert "始まったきっかけ: 記録なし" in deck_text.one_text({"item": {"book": "personal", "id": 1, "level": "task", "state": "todo", "title": "T",
                                                               "marks": [], "started_by": found}})


def test_long_words_are_cut_where_they_are_shown():
    shown_on_screen = run_reason.shown_words("[aloud] a\nb " + "x" * 600)

    assert shown_on_screen.startswith("a b xxx") and shown_on_screen.endswith("x…") and len(shown_on_screen) == run_reason.SHOWN_WORDS_CHARS + 1
