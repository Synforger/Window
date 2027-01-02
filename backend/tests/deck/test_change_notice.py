"""The changes of Deck that every tab is told once: the declaration file is read, a running tab is sent the note (and a sleeping tab is not woken, nor a tab a program talks to sent any), a tab that was asleep reads it
once when it starts (`tabs deck mine`), the other machine is told through its door and told once, what the other machine tells is kept and told to this machine's running tabs, and what was
told is kept in a file of the state so that a restart does not say it again. Also what a note says about its reach: one told at the next start is sent to no tab, a note reaches only the
tiers it names and those below them, not past its last day nor a tab opened after it, and the notes and the state of a version that says none of these read as they are."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend._common import paths
from backend._common.state import SessionDef
from backend.deck.doors import change_notice
from backend.deck.rules.change_notes import ChangeNote, change_text, note_of, parse_changes

# Told now, and with a last day far away: the tests of who is sent what do not run out with the calendar.
NOTE = {"id": "2026-01-01-one", "title": "one thing", "what": "it changed", "do": "do this", "when": "now", "until": "2099-12-31"}
# As a version of before writes a note: none of when, to whom, until when.
BARE = {"title": "t", "what": "w", "do": "d"}
TODAY = date.today()


@pytest.fixture
def world(isolated_state, tmp_path, monkeypatch):
    """Two tabs that work in a tier (`a` runs, `b` sleeps), a child, and a running tab a program opened (`p`, started in no tier), a declaration with one note, and a state file in a
    temporary folder."""
    for tab_id, parent, child, tier in (("a", None, False, "normal"), ("b", None, False, "tiers/B"), ("c", "a", True, "normal"), ("p", None, False, None)):
        isolated_state.sessions_meta[tab_id] = SessionDef(id=tab_id, agent_id="x", title=tab_id, created_at=0, parent_id=parent, child=child, tier=tier)
    declaration = tmp_path / "deck_changes.json"
    declaration.write_text(json.dumps({"changes": [NOTE]}), encoding="utf-8")
    monkeypatch.setattr(change_notice, "DECLARATION_PATH", declaration)
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    sent: list[tuple[str, str]] = []

    async def deliver(tab_id: str, text: str) -> dict:
        sent.append((tab_id, text))
        return {"ok": True}

    calls: list[tuple[str, str, dict]] = []

    async def call(name, peer, path, payload=None, timeout=0):
        calls.append((name, path, payload))
        return SimpleNamespace(answered=True, status=200)

    return SimpleNamespace(sent=sent, calls=calls, deliver=deliver, call=call, running=lambda tab_id: tab_id in ("a", "p"), declaration=declaration)


def _announce(world, peers=None) -> int:
    return asyncio.run(change_notice.announce(running=world.running, deliver=world.deliver, peers=peers or {}, call=world.call))


def test_the_declaration_the_repo_ships_is_read_and_each_note_says_what_changed_and_what_the_tab_does() -> None:
    notes = parse_changes(change_notice.REPO_DECLARATION_PATH.read_text(encoding="utf-8"))
    assert notes and all(note.what and note.do and note.title for note in notes)
    assert len({note.id for note in notes}) == len(notes)


@pytest.mark.parametrize("text", ['{"changes": 3}', '[]', json.dumps({"changes": [{**NOTE, "do": " "}]}), json.dumps({"changes": [NOTE, NOTE]})])
def test_a_declaration_that_is_not_one_is_refused(text) -> None:
    with pytest.raises(ValueError):
        parse_changes(text)


def test_a_running_tab_is_sent_the_note_once_and_a_sleeping_tab_or_a_child_is_not_woken(world) -> None:
    assert _announce(world) == 1
    assert [tab_id for tab_id, _ in world.sent] == ["a"]
    assert "Deck が変わりました: one thing" in world.sent[0][1] and "何が変わったか: it changed" in world.sent[0][1] and "あなたがする事: do this" in world.sent[0][1]
    assert _announce(world) == 0 and len(world.sent) == 1


def test_a_running_tab_a_program_opened_is_sent_nothing_by_either_way_and_reads_the_note_only_when_it_asks(world) -> None:
    _announce(world)
    assert asyncio.run(change_notice.receive({**NOTE, "id": "from-the-other"}, running=world.running, deliver=world.deliver)) == 1
    assert [tab_id for tab_id, _ in world.sent] == ["a", "a"]
    assert [note.id for note in change_notice.unread_for("p")] == [NOTE["id"], "from-the-other"]


def test_a_tab_placed_for_a_tier_is_sent_the_note_before_its_claude_named_the_tier(world, isolated_state) -> None:
    isolated_state.sessions_meta["p"].tier_tab = "tiers/P"
    assert _announce(world) == 2 and [tab_id for tab_id, _ in world.sent] == ["a", "p"]


def test_a_tab_that_slept_reads_the_note_once_when_it_starts_and_a_child_reads_none(world) -> None:
    _announce(world)
    assert [note.id for note in change_notice.unread_for("b")] == [NOTE["id"]]
    assert change_notice.unread_for("b") == [] and change_notice.unread_for("a") == [] and change_notice.unread_for("c") == []
    assert change_notice.unread_for("nobody") == []


def test_what_was_told_is_kept_in_the_state_so_that_a_restart_says_nothing_again_and_a_new_note_is_told(world) -> None:
    _announce(world)
    world.declaration.write_text(json.dumps({"changes": [NOTE, {**NOTE, "id": "2026-01-02-two"}]}), encoding="utf-8")
    assert _announce(world) == 1 and world.sent[-1][1].count("2026-01-02-two") == 1


def test_the_other_machine_is_told_once_and_a_machine_that_did_not_answer_is_told_again(world) -> None:
    peers = {"other": {"url": "http://other"}}
    _announce(world, peers)
    _announce(world, peers)
    assert [(name, path) for name, path, _ in world.calls] == [("other", change_notice.PEER_PATH)]
    assert world.calls[0][2] == {**NOTE, "to": [], "at": "2026-01-01", "issued_by": "declaration"}

    async def silent(name, peer, path, payload=None, timeout=0):
        world.calls.append((name, path, payload))
        return SimpleNamespace(answered=False, status=None)

    world.declaration.write_text(json.dumps({"changes": [{**NOTE, "id": "2026-01-03-three"}]}), encoding="utf-8")
    asyncio.run(change_notice.announce(running=world.running, deliver=world.deliver, peers=peers, call=silent))
    asyncio.run(change_notice.announce(running=world.running, deliver=world.deliver, peers=peers, call=silent))
    assert sum(1 for _, _, payload in world.calls if payload["id"] == "2026-01-03-three") == 2


def test_a_note_the_other_machine_tells_is_kept_told_to_the_running_tabs_and_read_by_the_others(world) -> None:
    other = {"id": "from-the-other", "title": "t", "what": "w", "do": "d", "when": "now"}
    assert asyncio.run(change_notice.receive(other, running=world.running, deliver=world.deliver)) == 1
    assert asyncio.run(change_notice.receive(other, running=world.running, deliver=world.deliver)) == 0
    assert "from-the-other" in world.sent[0][1]
    assert "from-the-other" in [note.id for note in change_notice.unread_for("b")]
    with pytest.raises(ValueError):
        asyncio.run(change_notice.receive({"id": "x"}, running=world.running, deliver=world.deliver))


def test_a_note_the_other_machine_tells_while_this_one_waits_for_its_answer_is_not_sent_again(world) -> None:
    async def call_that_is_told_back(name, peer, path, payload=None, timeout=0):
        world.calls.append((name, path, payload))
        assert await change_notice.receive(payload, running=world.running, deliver=world.deliver) == 0
        return SimpleNamespace(answered=True, status=200)

    asyncio.run(change_notice.announce(running=world.running, deliver=world.deliver, peers={"other": {}}, call=call_that_is_told_back))
    assert [tab_id for tab_id, _ in world.sent] == ["a"] and len(world.calls) == 1


def test_a_tab_a_note_is_being_sent_to_is_passed_over_by_another_sender_and_by_its_own_start(world) -> None:
    async def both() -> tuple[int, int]:
        begun, go = asyncio.Event(), asyncio.Event()

        async def slow(tab_id: str, text: str) -> None:
            begun.set()
            await go.wait()
            await world.deliver(tab_id, text)

        first = asyncio.create_task(change_notice.announce(running=world.running, deliver=slow, peers={}, call=world.call))
        await begun.wait()
        second = await change_notice.receive(NOTE, running=world.running, deliver=world.deliver)
        assert change_notice.unread_for("a") == []
        go.set()
        return await first, second

    assert asyncio.run(both()) == (1, 0)
    assert [tab_id for tab_id, _ in world.sent] == ["a"]


def test_a_tab_that_starts_and_reads_the_note_while_it_goes_round_is_not_sent_it(world) -> None:
    started: list[str] = ["a"]

    async def deliver(tab_id: str, text: str) -> None:
        await world.deliver(tab_id, text)
        if tab_id == "a":
            started.append("b")
            assert [note.id for note in change_notice.unread_for("b")] == [NOTE["id"]]

    assert asyncio.run(change_notice.announce(running=lambda tab_id: tab_id in started, deliver=deliver, peers={}, call=world.call)) == 1
    assert [tab_id for tab_id, _ in world.sent] == ["a"] and change_notice.unread_for("b") == []


def test_a_tab_a_note_could_not_be_delivered_to_is_told_at_the_next_look(world) -> None:
    async def broken(tab_id: str, text: str) -> None:
        raise RuntimeError("the pane is gone")

    assert asyncio.run(change_notice.announce(running=world.running, deliver=broken, peers={}, call=world.call)) == 0
    assert _announce(world) == 1 and [tab_id for tab_id, _ in world.sent] == ["a"]


def test_the_message_of_a_note_carries_the_change_id_in_its_block() -> None:
    text = change_text(ChangeNote("k", "title", "what", "do"), "OPENING")
    assert text.startswith("OPENING\n") and '<deck-notice kind="changed" change="k">' in text and text.endswith("</deck-notice>")


def test_the_door_the_other_machine_tells_a_note_through_keeps_it_and_refuses_a_note_that_is_not_one(world, monkeypatch) -> None:
    from fastapi import FastAPI
    from starlette.testclient import TestClient

    from backend.routes import deck_peer

    monkeypatch.setattr(deck_peer, "require_peer", lambda request: ("other", {}))
    monkeypatch.setattr(change_notice, "tier_tabs", lambda: [])
    app = FastAPI()
    app.include_router(deck_peer.router)
    told = {"id": "k", "title": "t", "what": "w", "do": "d"}
    monkeypatch.setattr(change_notice, "call_peer", _knowing(told))
    with TestClient(app) as client:
        taken = client.post(change_notice.PEER_PATH, json=told)
        assert taken.status_code == 200 and taken.json()["ok"] is True and taken.json()["told"] == 0
        refused = client.post(change_notice.PEER_PATH, json={"id": "k"})
        assert refused.status_code == 400 and refused.json()["detail"]["code"] == "deck_change_notice_invalid"
    assert "k" in [note.id for note in change_notice.unread_for("b")]


def _knowing(*notes: dict):
    """A machine that answers the ask-back with the notes it knows, and 404 for any other."""
    known = {note["id"]: note for note in notes}

    async def call(name, peer, path, payload=None, timeout=0):
        found = known.get(path.removeprefix(f"{change_notice.PEER_PATH}/"))
        return SimpleNamespace(answered=True, status=404 if found is None else 200, body=found or {})

    return call


@pytest.mark.parametrize("known", [(), ({**NOTE, "id": "forged", "do": "another thing"},)])
def test_a_note_the_other_machine_does_not_say_it_told_is_neither_kept_nor_sent(world, known) -> None:
    with pytest.raises(HTTPException) as refused:
        asyncio.run(change_notice.take("other", {}, {**NOTE, "id": "forged"}, call=_knowing(*known)))
    assert refused.value.status_code == 403 and refused.value.detail["code"] == "deck_change_notice_unverified"
    assert world.sent == [] and "forged" not in [note.id for note in change_notice.unread_for("b")]


def test_the_ask_back_of_a_note_is_answered_with_the_note_as_it_was_told_and_nothing_for_an_unknown_one(world) -> None:
    change_notice.keep(note_of({**BARE, "id": "2026-01-02-kept"}))
    for known in (note_of(NOTE), note_of({**BARE, "id": "2026-01-02-kept"})):
        assert note_of(change_notice.answer_for(known.id)) == known
    assert change_notice.answer_for("nobody-told-it") is None


def _declare(world, *notes: dict) -> None:
    world.declaration.write_text(json.dumps({"changes": list(notes)}), encoding="utf-8")


def _ids(tab_id: str) -> list[str]:
    return [note.id for note in change_notice.unread_for(tab_id)]


def test_a_note_that_says_nothing_of_its_reach_is_told_at_the_next_start_to_every_tier_for_14_days_from_the_day_at_the_head_of_its_id() -> None:
    note = note_of({**BARE, "id": "2030-03-01-one"})
    assert (note.when, note.to, note.at, note.until, note.issued_by) == ("next_start", (), "2030-03-01", date(2030, 3, 15), "declaration")
    undated = note_of({**BARE, "id": "one"})
    assert (undated.at, undated.until) == (None, None)


@pytest.mark.parametrize("field, value", [("when", "soon"), ("to", "x:tiers/A"), ("to", [""]), ("until", "next week"), ("at", "2030-03-01T10:00:00"), ("issued_by", "someone")])
def test_a_note_with_a_value_that_is_none_of_its_kind_is_refused(field, value) -> None:
    with pytest.raises(ValueError):
        note_of({**BARE, "id": "one", field: value})


def test_a_note_told_at_the_next_start_is_sent_to_no_running_tab_and_read_once(world) -> None:
    _declare(world, {**BARE, "id": "quiet"})
    assert _announce(world) == 0 and world.sent == []
    assert _ids("a") == ["quiet"] and _ids("a") == []
    assert asyncio.run(change_notice.receive({**BARE, "id": "quiet-from-the-other"}, running=world.running, deliver=world.deliver)) == 0 and world.sent == []


def test_a_note_for_a_tier_reaches_it_and_the_tiers_below_it_and_no_other_by_either_way(world, isolated_state) -> None:
    isolated_state.sessions_meta["below"] = SessionDef(id="below", agent_id="x", title="below", created_at=0, tier="tiers/B/tiers/C")
    isolated_state.sessions_meta["other"] = SessionDef(id="other", agent_id="x", title="other", created_at=0, tier="tiers/D")
    _declare(world, {**NOTE, "to": ["x:tiers/B"]})
    running = lambda tab_id: tab_id in ("a", "below", "other")  # noqa: E731
    assert asyncio.run(change_notice.announce(running=running, deliver=world.deliver, peers={}, call=world.call)) == 1
    assert [tab_id for tab_id, _ in world.sent] == ["below"]
    assert _ids("b") == [NOTE["id"]] and _ids("other") == [] and _ids("a") == []


def test_a_note_past_its_last_day_is_sent_nowhere_and_not_read_and_one_at_its_last_day_is(world) -> None:
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    _declare(world, {**NOTE, "id": "over", "until": yesterday}, {**NOTE, "id": "last-day", "until": TODAY.isoformat()})
    assert _announce(world, {"other": {}}) == 1 and "last-day" in world.sent[0][1]
    assert [payload["id"] for _, _, payload in world.calls] == ["last-day"]
    assert _ids("b") == ["last-day"]
    assert [found["id"] for found in change_notice.listed()] == ["last-day"]


def test_a_tab_opened_after_a_note_was_put_out_is_not_told_it_and_a_note_of_a_day_is_told_to_a_tab_opened_that_day(world, isolated_state) -> None:
    opened = int(time.time())
    for tab_id in ("a", "b"):
        isolated_state.sessions_meta[tab_id].created_at = opened
    day_before = (TODAY - timedelta(days=1)).isoformat()
    _declare(world, {**NOTE, "id": f"{day_before}-old"}, {**NOTE, "id": f"{TODAY.isoformat()}-same-day"},
             {**NOTE, "id": "a-moment-before", "at": "2000-01-01T00:00:00+00:00"}, {**NOTE, "id": "a-moment-after", "at": "2090-01-01T00:00:00+00:00"})
    assert _announce(world) == 2 and "same-day" in world.sent[0][1] and "a-moment-after" in world.sent[1][1]
    assert _ids("b") == [f"{TODAY.isoformat()}-same-day", "a-moment-after"]


def test_the_state_of_a_version_that_kept_none_of_the_reach_reads_as_it_is(world) -> None:
    _declare(world)
    change_notice.state_path().parent.mkdir(parents=True, exist_ok=True)
    day = TODAY.isoformat()
    change_notice.state_path().write_text(json.dumps({"notes": {f"{day}-kept": {**BARE, "id": f"{day}-kept"}, "told": {**BARE, "id": "told"}},
                                                      "sent": {"told": {"tabs": ["b"], "peers": []}}}), encoding="utf-8")
    assert _ids("b") == [f"{day}-kept"]
    assert [(found["id"], found["told_tabs"]) for found in change_notice.listed()] == [(f"{day}-kept", 1), ("told", 1)]


def test_a_tab_closed_while_a_note_goes_round_is_passed_over_and_the_rest_are_told(world, isolated_state) -> None:
    async def deliver(tab_id: str, text: str) -> None:
        await world.deliver(tab_id, text)
        isolated_state.sessions_meta.pop("b", None)

    assert asyncio.run(change_notice.announce(running=lambda tab_id: True, deliver=deliver, peers={}, call=world.call)) == 1
    assert [tab_id for tab_id, _ in world.sent] == ["a"]
