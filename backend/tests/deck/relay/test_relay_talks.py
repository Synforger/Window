"""The talks of a row between two machines: the machine that keeps the book holds them, the machine of the tab takes the answer, both screens read the
same talks, and words cross only as judged by the machine that hands them over."""
from __future__ import annotations

import json

import pytest
from fastapi import HTTPException

from backend.deck.doors import talk_replies
from backend.deck.store import talk_waits
from backend.peers import peer_call
from backend.tests.deck.deck_env import DECK_TIER, deck_env, make_tree  # noqa: F401
from backend.tests.deck.relay.two_machines import machines  # noqa: F401
from backend.tests.deck.talk_env import Records, records, said, stop, sweep, user  # noqa: F401

WORDS = "what is this about"
CLIENT_TIER = "tiers/AP/tiers/Client"


@pytest.fixture
def two(records, machines):
    """The company has the tabs `ses_client` and `ses_deck`, home has `ses_far`; the book `personal` is kept at home."""
    make_tree(machines)
    machines.machines.split(company={"ses_deck": DECK_TIER, "ses_client": CLIENT_TIER}, home={"ses_far": DECK_TIER})
    machines.records = records
    return machines


def _task(env, counterpart: str) -> int:
    rows = [item for book in env.screen.get("/deck/operator/items?book=personal").json()["books"] for item in book["items"]]
    task = next(item["id"] for item in rows if item["level"] == "task")
    moved = env.screen.patch(f"/deck/operator/items/personal/{task}", json={"changes": {"counterpart_tab": counterpart}})
    assert moved.status_code == 200, moved.text
    return task


def _on(env, machine: str, work):
    before = env.machines.now
    env.machines.use(machine)
    try:
        return work()
    finally:
        env.machines.use(before)


def _talks(env, row: int, machine: str = "company") -> list[dict]:
    answer = _on(env, machine, lambda: env.screen.get(f"/deck/operator/items/personal/{row}/talks"))
    assert answer.status_code == 200, answer.text
    return answer.json()["talks"]


def _send(env, row: int, machine: str = "company", text: str = WORDS):
    sent = _on(env, machine, lambda: env.screen.post(f"/deck/operator/items/personal/{row}/message", json={"text": text}))
    env.machines.flush()
    return sent


def _turn(env, machine: str, tab: str, answer: str) -> None:
    """The turn of `tab` on `machine` that reads what was last typed into it and answers `answer`."""
    typed = [text for where, to, text in env.machines.delivered if (where, to) == (machine, tab)]

    def work() -> None:
        env.records.write(tab, user(typed[-1] if typed else WORDS), said(answer))
        stop(env, tab, answer)

    _on(env, machine, work)


def _asked(env, text: str) -> list[dict]:
    return [call for call in env.guard.calls("write") if text in call["text"]]


@pytest.mark.parametrize("screen", ["company", "home"])
@pytest.mark.parametrize("tab_machine", ["company", "home"])
def test_words_reach_the_tab_wherever_it_and_the_screen_are_and_both_screens_read_one_talk(two, screen, tab_machine):
    tab = "ses_client" if tab_machine == "company" else "ses_far"
    row = _task(two, "company:ses_client" if tab_machine == "company" else "ses_far")
    two.records.open(tab)
    sent = _send(two, row, screen)
    assert sent.status_code == 200, sent.text
    assert [(where, to) for where, to, _ in two.machines.delivered] == [(tab_machine, tab)]
    seen = tab if screen == tab_machine else f"{tab_machine}:{tab}"
    assert (sent.json()["tab"], sent.json()["tab_name"], sent.json()["talk"]) == (seen, tab, 1)
    _turn(two, tab_machine, tab, "it is the map")
    for reader in ("company", "home"):
        [talk] = _talks(two, row, reader)
        assert (talk["state"], talk["reply"], talk["tab_name"]) == ("answered", "it is the map", tab)
        assert talk["tab"] == (tab if reader == tab_machine else f"{tab_machine}:{tab}")


def test_words_for_a_tab_of_the_other_machine_are_judged_before_they_are_handed_over_and_a_refusal_sends_nothing(two):
    two.guard.answer(write={"status": 1, "reason": "a word of the boundary"})
    for screen, counterpart in (("home", "company:ses_client"), ("company", "ses_far")):
        row = _task(two, counterpart)
        refused = _send(two, row, screen)
        assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "deck_refused"), (screen, refused.text)
    assert two.machines.delivered == []
    two.guard.answer(write={"status": 0})
    assert _talks(two, row) == []


def test_words_refused_for_the_other_book_still_reach_a_tab_of_this_machine_and_leave_no_talk(two):
    row = _task(two, "company:ses_client")
    two.guard.answer(write={"status": 1, "reason": "a word of the boundary"})
    sent = _send(two, row, "company")
    assert sent.status_code == 200 and (sent.json()["tab"], sent.json()["talk"]) == ("ses_client", None), sent.text
    two.guard.answer(write={"status": 0})
    assert [(where, to) for where, to, _ in two.machines.delivered] == [("company", "ses_client")] and _talks(two, row) == []


def test_a_machine_that_does_not_answer_refuses_the_words_and_no_other_tab_gets_them(two):
    row = _task(two, "company:ses_client")
    two.machines.down.add("company")
    refused = _send(two, row, "home")
    assert (refused.status_code, refused.json()["detail"]["code"]) == (503, "deck_tab_unreachable"), refused.text
    assert two.machines.delivered == []
    two.machines.down.clear()


@pytest.mark.parametrize("screen", ["company", "home"])
def test_a_machine_that_falls_silent_while_the_words_are_typed_leaves_them_unsure_at_the_keeper_and_they_are_sent_again_once(two, screen, monkeypatch):
    row = _task(two, "company:ses_client")
    two.records.open("ses_client")
    carry_on = two.machines.call

    def call(url: str, payload: dict | None, timeout: float) -> tuple[int, dict]:
        body = payload.get("body") if payload else None
        if isinstance(body, dict) and str(payload.get("path", "")).endswith("/talks/deliver") and body.get("words") is not None:
            raise TimeoutError("sent, and no answer")
        return carry_on(url, payload, timeout)

    monkeypatch.setattr(peer_call, "_call_peer", call)
    assert _send(two, row, "home").status_code == 200
    [talk] = _talks(two, row, "home")
    assert (talk["state"], talk["reason"], talk["words"]) == ("unsure", "deck_tab_unreachable", WORDS)
    unsent = _on(two, "home", lambda: two.screen.get("/deck/operator/your-turn").json()["unsent"])
    assert [(line["words"], line["state"]) for line in unsent] == [(WORDS, "unsure")]
    monkeypatch.setattr(peer_call, "_call_peer", carry_on)
    two.machines.forget_health()

    def again():
        answer = _on(two, screen, lambda: two.screen.post(f"/deck/operator/items/personal/{row}/talks/{talk['id']}/resend"))
        two.machines.flush()
        return answer

    assert again().status_code == 200
    refused = again()
    assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "deck_talk_not_unsent")
    assert [(where, to) for where, to, _ in two.machines.delivered] == [("company", "ses_client")]
    assert _talks(two, row, "home")[0]["state"] == "waiting"


def test_words_that_did_not_get_through_at_the_other_machine_stand_in_the_your_turn_of_the_screen_that_reads_that_book(two, monkeypatch):
    row = _task(two, "ses_far")
    two.machines.env.fail["ses_far"] = HTTPException(409, {"code": "agent_message_receiver_not_ready", "message": "no"})
    assert _send(two, row, "company").status_code == 200
    unsent = two.screen.get("/deck/operator/your-turn").json()["unsent"]
    assert [(line["item"]["book"], line["words"], line["state"]) for line in unsent] == [("personal", WORDS, "failed")]


@pytest.mark.parametrize("screen", ["home", "company"])
def test_words_that_did_not_get_through_are_deleted_from_either_screen_by_the_machine_that_keeps_the_book(two, screen):
    row = _task(two, "ses_far")
    two.machines.env.fail["ses_far"] = HTTPException(409, {"code": "agent_message_receiver_not_ready", "message": "no"})
    assert _send(two, row, "company").status_code == 200
    [talk] = _talks(two, row)
    deleted = _on(two, screen, lambda: two.screen.post(f"/deck/operator/items/personal/{row}/talks/{talk['id']}/discard"))
    assert deleted.status_code == 200, deleted.text
    assert _talks(two, row, "home") == [] == _talks(two, row, "company")
    assert two.screen.get("/deck/operator/your-turn").json()["unsent"] == []


def test_an_answer_is_judged_by_the_machine_of_the_tab_before_it_crosses(two):
    row = _task(two, "company:ses_client")
    two.records.open("ses_client")
    assert _send(two, row).status_code == 200
    two.guard.answer(write={"refuse_containing": "boundary-word"})
    before = len(two.machines.calls)
    _turn(two, "company", "ses_client", "an answer with boundary-word")
    crossed = [call for call in two.machines.calls[before:] if call[1] == "POST"]
    assert crossed and len(_asked(two, "boundary-word")) == 1, "judged once, where it was written"
    [talk] = _talks(two, row)
    assert (talk["state"], talk["reply"]) == ("elsewhere", None)


def test_a_judged_answer_is_kept_while_the_keeper_is_away_and_handed_over_when_it_is_back(two):
    row = _task(two, "company:ses_client")
    two.records.open("ses_client")
    assert _send(two, row).status_code == 200
    two.machines.down.add("home")
    _turn(two, "company", "ses_client", "kept for later")
    assert _asked(two, "kept for later") and [wait.reply for wait in talk_waits.all_waits()] == ["kept for later"]
    two.machines.down.clear()
    two.machines.forget_health()
    sweep(two)
    assert talk_waits.all_waits() == []
    [talk] = _talks(two, row)
    assert (talk["state"], talk["reply"]) == ("answered", "kept for later")


def _refuse_replies(env, monkeypatch, status: int, detail: object, times: int) -> list[int]:
    """The keeper answers the first `times` handings of an outcome with `status` and `detail`. → one entry for each it refused."""
    refused: list[int] = []
    carry_on = env.machines.call

    def call(url: str, payload: dict | None, timeout: float) -> tuple[int, dict]:
        if payload is not None and str(payload.get("path", "")).endswith("/reply") and len(refused) < times:
            refused.append(status)
            return status, {"detail": detail}
        return carry_on(url, payload, timeout)

    monkeypatch.setattr(peer_call, "_call_peer", call)
    return refused


def test_an_answer_the_keeper_fails_to_take_is_handed_over_at_a_later_look(two, monkeypatch):
    row = _task(two, "company:ses_client")
    two.records.open("ses_client")
    assert _send(two, row).status_code == 200
    refused = _refuse_replies(two, monkeypatch, 500, "boom", 1)
    _turn(two, "company", "ses_client", "taken the second time")
    assert refused == [500] and _talks(two, row)[0]["reply"] == "taken the second time"


def test_an_answer_for_a_talk_the_keeper_no_longer_has_is_given_up(two, monkeypatch):
    row = _task(two, "company:ses_client")
    two.records.open("ses_client")
    assert _send(two, row).status_code == 200
    _refuse_replies(two, monkeypatch, 404, {"code": "deck_not_found", "message": "gone"}, 9)
    _turn(two, "company", "ses_client", "nobody waits for this")
    assert talk_waits.all_waits() == []


def test_an_answer_the_keeper_never_takes_is_given_up_once_it_is_too_old(two, monkeypatch):
    row = _task(two, "company:ses_client")
    two.records.open("ses_client")
    assert _send(two, row).status_code == 200
    _refuse_replies(two, monkeypatch, 500, "boom", 9)
    _turn(two, "company", "ses_client", "never taken")
    assert len(talk_waits.all_waits()) == 1
    monkeypatch.setattr(talk_replies, "WAIT_KEPT_SEC", -1.0)
    sweep(two)
    assert talk_waits.all_waits() == []


def test_an_answer_the_machine_of_the_tab_cannot_judge_does_not_cross(two, monkeypatch):
    from backend.deck.doors import guard_commands  # noqa: PLC0415

    row = _task(two, "company:ses_client")
    two.records.open("ses_client")
    assert _send(two, row).status_code == 200
    monkeypatch.setattr(guard_commands, "PEERS_SCRIPT", two.root / "no-such-peers.py")
    two.guard.configure(deck_write_check=None)
    _turn(two, "company", "ses_client", "nobody judged this")
    carried = [json.dumps(path.read_text()) for path in (two.root / "data-company" / "deck_relayed").glob("*.json")]
    assert carried and not any("nobody judged this" in text for text in carried)
    two.guard.configure(deck_write_check=None)
    assert _talks(two, row)[0]["state"] == "elsewhere"


def test_words_sent_in_the_chat_of_this_machine_are_kept_at_the_keeper_and_answered(two):
    row = _task(two, "company:ses_client")
    two.records.open("ses_client")
    kept = two.screen.post(f"/deck/operator/items/personal/{row}/talks", json={"text": WORDS, "tab": "ses_client"})
    assert kept.status_code == 200, kept.text
    assert two.machines.delivered == []
    [talk] = _talks(two, row, "home")
    assert (talk["via"], talk["tab"], talk["tab_name"], talk["state"]) == ("chat", "company:ses_client", "ses_client", "waiting")
    _turn(two, "company", "ses_client", "answered in the chat")
    assert _talks(two, row, "home")[0]["reply"] == "answered in the chat"


def test_words_of_the_chat_the_machine_refuses_to_copy_are_not_kept(two):
    row = _task(two, "company:ses_client")
    two.records.open("ses_client")
    two.guard.answer(write={"status": 1, "reason": "a word of the boundary"})
    before = len(two.machines.calls_to("/agent-messages/deck/relay"))
    refused = two.screen.post(f"/deck/operator/items/personal/{row}/talks", json={"text": WORDS, "tab": "ses_client"})
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "deck_refused")
    assert len(two.machines.calls_to("/agent-messages/deck/relay")) == before, "nothing left this machine"


def test_the_doors_between_the_machines_take_only_what_the_other_machine_carried(two):
    row = _task(two, "company:ses_client")
    body = {"talk": None, "tab": "ses_client", "tiers": [], "place": False, "fallback": False, "words": None, "title": "t", "send": False}
    for path, sent in ((f"/deck/operator/items/personal/{row}/talks/deliver", body), (f"/deck/operator/items/personal/{row}/talks/1/reply", {"state": "answered", "reply": "x"})):
        answer = _on(two, "home", lambda: two.screen.post(path, json=sent))
        assert (answer.status_code, answer.json()["detail"]["code"]) == (403, "deck_relay_only"), path
        assert two.public.post(path, json=sent).status_code == 403
    two.machines.trust_nothing_from("home")
    refused = _send(two, row, "home")
    assert refused.status_code == 403 and two.machines.delivered == []
