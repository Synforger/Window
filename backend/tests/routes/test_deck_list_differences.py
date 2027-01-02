"""The list of this machine's books read as the difference from a picture the screen holds (`since`): what it brings, laid over that
picture, is the whole list; a mark the backend does not know gets every row."""
from __future__ import annotations

import pytest

from backend.deck.doors import list_pictures
from backend.deck.doors.list_pictures import PICTURES_KEPT, ListPictures
from backend.tests.deck.builders import ACTUALS, ESTIMATES
from backend.tests.deck.deck_env import deck_env, make_tree  # noqa: F401

LIST = "/deck/operator/items"


def _read(env, since: str | None = None) -> dict:
    answer = env.screen.get(LIST, params={"here": "true", **({"since": since} if since else {})})
    assert answer.status_code == 200
    return answer.json()


def _laid(held: dict, answer: dict) -> dict:
    """What the screen makes of a difference (`frontend/src/features/deck/heldItems.js`)."""
    assert answer["since"] == held["picture"]
    books = []
    for book in answer["books"]:
        rows = {row["id"]: row for old in held["books"] if old["name"] == book["name"] for row in old["items"]}
        for number in book["gone"]:
            del rows[number]
        rows.update({row["id"]: row for row in book["items"]})
        kept = {name: value for name, value in book.items() if name not in ("gone", "order", "items")}
        books.append({**kept, "items": [rows[number] for number in book.get("order", list(rows))]})
    return {**{name: value for name, value in answer.items() if name != "since"}, "books": books}


def _unmarked(answer: dict) -> dict:
    return {name: value for name, value in answer.items() if name != "picture"}


def _rows_of(answer: dict) -> list[dict]:
    return [row for book in answer["books"] for row in book["items"]]


def test_each_write_comes_as_the_rows_it_changed_and_makes_the_whole_list(deck_env) -> None:
    env = deck_env
    ids = make_tree(env)

    def add_row():
        return env.screen.post(LIST, json={"book": "personal", "fields": {
            "level": "task", "no_depends": True, "parent_id": ids["project"], "title": "Second", "assignee": "me", "done_condition": "it works",
            "start_planned": "2099-12-01", "due": "2099-12-20", **ESTIMATES, **ACTUALS}})

    writes = [
        lambda: env.screen.patch(f"{LIST}/personal/{ids['task']}", json={"changes": {"next_step": "look"}}),
        lambda: env.screen.post(f"{LIST}/personal/{ids['task']}/state", json={"to": "doing"}),
        add_row,
        lambda: env.screen.post("/deck/operator/links", json={"book": "personal", "item_id": ids["task"], "kind": "related",
                                                              "other_id": ids["project"]}),
        lambda: env.screen.post(f"{LIST}/personal/{ids['task']}/state", json={"to": "cancelled", "reason": "no longer wanted"}),
    ]
    held = _read(env)
    assert "since" not in held and held["picture"]
    for number, write in enumerate(writes):
        assert write().status_code == 200, number
        difference = _read(env, held["picture"])
        whole = _read(env)
        assert difference["since"] == held["picture"], number
        had = {row["id"]: row for row in _rows_of(held)}
        assert _rows_of(difference) == [row for row in _rows_of(whole) if row != had.get(row["id"])], number
        held = _laid(held, difference)
        assert _unmarked(held) == _unmarked(whole), number
        assert held["picture"] == whole["picture"], "the same rows have the same mark"


def test_nothing_changed_brings_no_row_and_keeps_the_mark(deck_env) -> None:
    make_tree(deck_env)
    first = _read(deck_env)
    again = _read(deck_env, first["picture"])
    assert again["since"] == again["picture"] == first["picture"]
    assert _rows_of(again) == [] and [book["gone"] for book in again["books"]] == [[] for _ in again["books"]]


def test_a_mark_the_backend_does_not_know_gets_every_row(deck_env) -> None:
    ids = make_tree(deck_env)
    answer = _read(deck_env, "not-a-mark")
    assert "since" not in answer and {row["id"] for row in _rows_of(answer)} == set(ids.values())
    assert all("gone" not in book for book in answer["books"])


def test_the_read_of_the_other_machines_too_takes_no_mark_and_gives_none(deck_env) -> None:
    make_tree(deck_env)
    first = _read(deck_env)
    whole = deck_env.screen.get(LIST, params={"since": first["picture"]}).json()
    assert "picture" not in whole and "since" not in whole and _rows_of(whole)


def test_each_row_is_written_once(deck_env, monkeypatch) -> None:
    ids = make_tree(deck_env)
    first = _read(deck_env)
    written: list[int] = []
    encoded = list_pictures._encoded

    def count(value):
        if isinstance(value, dict) and "level" in value:
            written.append(value["id"])
        return encoded(value)

    monkeypatch.setattr(list_pictures, "_encoded", count)
    for since in (None, first["picture"]):
        written.clear()
        _read(deck_env, since)
        assert sorted(written) == sorted(ids.values())


def _answer(*numbers: int, said: str = "a") -> dict:
    return {"ok": True, "books": [{"name": "personal", "items": [{"id": number, "title": said} for number in numbers]}]}


def _told(pictures: ListPictures, answer: dict, since: str | None = None) -> dict:
    import json
    return json.loads(pictures.written(answer, since))


def test_a_row_that_left_and_a_new_order_are_told() -> None:
    pictures = ListPictures()
    first = _told(pictures, _answer(1, 2, 3))
    left = _told(pictures, _answer(1, 3), first["picture"])
    assert left["books"][0] == {"name": "personal", "items": [], "gone": [2]}
    moved = _told(pictures, _answer(3, 1), left["picture"])
    assert moved["books"][0]["order"] == [3, 1] and moved["books"][0]["items"] == []
    assert moved["picture"] != left["picture"], "the same rows in another order are another picture"


def test_another_set_of_books_gets_every_row() -> None:
    pictures = ListPictures()
    first = _told(pictures, _answer(1))
    other = {"ok": True, "books": [*_answer(1)["books"], {"name": "second", "items": []}]}
    assert "since" not in _told(pictures, other, first["picture"])


def test_the_oldest_pictures_are_forgotten() -> None:
    pictures = ListPictures()
    marks = [_told(pictures, _answer(1, said=str(number)))["picture"] for number in range(PICTURES_KEPT + 1)]
    assert len(set(marks)) == PICTURES_KEPT + 1
    assert "since" in _told(pictures, _answer(1), marks[1])
    assert "since" not in _told(pictures, _answer(1), marks[0])


@pytest.mark.parametrize("since", [None, "unknown"])
def test_what_is_written_is_what_the_json_response_writes(since) -> None:
    from fastapi.responses import JSONResponse
    answer = _answer(1, 2, said="題 \" \\ \n")
    written = ListPictures().written(answer, since)
    mark = _told(ListPictures(), answer)["picture"]
    assert len(written) == len(JSONResponse({**answer, "picture": mark}).body)
