"""A notice a tab puts out (`tabs deck notice add`, `POST /deck/notices`): only a tab of a tier the configuration lists may, the words are judged by the guard, a notice told at
the next start is sent to no tab and read once, one told now goes to the running tabs it reaches and never to the tab that put it out, the other machine is handed it when it is
put out, and the list says who got it. A refused call keeps nothing."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from backend.deck.doors import change_notice
from backend.routes import agent_messages
from backend.tests.deck.deck_env import AGENT, deck_env  # noqa: F401

PUTTING = f"{AGENT}:tiers/P"
OTHER = f"{AGENT}:tiers/Q"
WORDS = {"title": "A number moved", "what": "The door has another number.", "do": "Write the new number."}


@pytest.fixture
def notices(deck_env, monkeypatch):
    """Tabs `ses_deck` (tier `tiers/P`, which may put a notice out), `ses_client` (`tiers/Q`) and `ses_company` (below `tiers/Q`), all running."""
    for tab_id, tier in (("ses_deck", "tiers/P"), ("ses_client", "tiers/Q"), ("ses_company", "tiers/Q/tiers/R")):
        deck_env.tabs[tab_id].tier = tier
    deck_env.guard.configure(deck_notice_tiers=[PUTTING])
    sent: list[tuple[str, str]] = []

    async def deliver(tab_id: str, text: str) -> dict:
        sent.append((tab_id, text))
        return {"ok": True}

    monkeypatch.setattr(agent_messages, "_tab_running", lambda tab_id: True)
    monkeypatch.setattr(agent_messages, "deliver_or_keep", deliver)
    deck_env.sent = sent
    return deck_env


def _add(env, tab: str = "ses_deck", **extra):
    return env.client.post("/deck/notices", json={"tab": tab, **WORDS, **extra})


def _changes(env, tab: str) -> list[dict]:
    return env.client.get("/deck/mine", params={"tab": tab}).json()["changes"]


def test_a_notice_told_at_the_next_start_is_sent_to_no_running_tab_and_read_once_by_every_other_tab(notices) -> None:
    made = _add(notices)
    assert made.status_code == 200, made.text
    note = made.json()["notice"]
    assert (note["when"], note["to"], note["told_tabs"], note["issued_by"]) == ("next_start", [], 0, "command")
    assert note["until"] == (date.today() + timedelta(days=14)).isoformat()
    assert notices.sent == []
    assert [found["id"] for found in _changes(notices, "ses_client")] == [note["id"]] and _changes(notices, "ses_client") == []
    assert _changes(notices, "ses_deck") == []
    assert notices.client.get("/deck/notices", params={"tab": "ses_client"}).json()["notices"][0]["told_tabs"] == 1


def test_a_notice_told_now_goes_to_the_running_tabs_it_reaches_under_its_own_heading(notices) -> None:
    made = _add(notices, when="now", to=["tiers/Q/tiers/R"])
    assert made.status_code == 200, made.text
    assert [tab_id for tab_id, _ in notices.sent] == ["ses_company"]
    assert "器の知らせ: A number moved" in notices.sent[0][1] and "Deck が変わりました" not in notices.sent[0][1]
    assert _changes(notices, "ses_client") == [] and _changes(notices, "ses_company") == []


def test_a_notice_for_a_tier_reaches_the_tiers_below_it(notices) -> None:
    assert _add(notices, when="now", to=[OTHER]).status_code == 200
    assert sorted(tab_id for tab_id, _ in notices.sent) == ["ses_client", "ses_company"]


@pytest.mark.parametrize("tiers", [[PUTTING], []])
def test_a_tab_of_a_tier_that_is_not_listed_is_refused_and_nothing_is_kept(notices, tiers) -> None:
    notices.guard.configure(deck_notice_tiers=tiers)
    refused = _add(notices, tab="ses_client", when="now")
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "notice_not_yours"
    assert notices.sent == [] and not change_notice.state_path().exists()


@pytest.mark.parametrize("extra", [{"when": "soon"}, {"title": " "}, {"until": "2000-01-01"}, {"until": "soon"}, {"to": ["operator"]}, {"to": [""]}, {"to": ["nobody"]}])
def test_words_that_make_no_notice_are_refused_and_nothing_is_kept(notices, extra) -> None:
    refused = _add(notices, **{"when": "now", **extra})
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "deck_notice_invalid"
    assert notices.sent == [] and not change_notice.state_path().exists()


def test_words_the_guard_refuses_are_not_kept(notices) -> None:
    notices.guard.answer(write={"refuse_containing": "another number"})
    refused = _add(notices, when="now")
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "deck_refused"
    assert notices.sent == [] and not change_notice.state_path().exists()
    notices.guard.answer(write={"refuse_containing": "tiers/Q"})
    assert _add(notices, to=["tiers/Q"]).status_code == 403 and not change_notice.state_path().exists()
    assert notices.guard.calls("write")[-1]["flags"]["--to-place"] == str(notices.root / "state")


def test_the_other_machine_is_handed_the_notice_when_it_is_put_out(notices, monkeypatch) -> None:
    notices.guard.configure(deck_notice_tiers=[PUTTING], agent_message_peers={"other": {"url": "http://other", "address": "100.64.1.9"}})
    calls: list[dict] = []

    async def call(name, peer, path, payload=None, timeout=0):
        calls.append(payload)
        return SimpleNamespace(answered=True, status=200)

    monkeypatch.setattr(change_notice, "call_peer", call)
    made = _add(notices)
    assert made.status_code == 200, made.text
    assert [(payload["when"], payload["issued_by"]) for payload in calls] == [("next_start", "command")]
    assert made.json()["notice"]["told_peers"] == ["other"] and made.json()["notice"]["waiting_peers"] == []
