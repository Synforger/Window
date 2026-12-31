"""A login that ended stops tab after tab, and the operator is told once; the next time it ends, once again
(`tab_stop/alert_patrol.py`). The records are real files; the push, the sending of a message and the accounts' login
files are replaced."""
from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

import backend.error_resume.error_patrol as error_patrol
import backend.error_resume.error_sensors as sensors
import backend.tab_stop.alert_patrol as patrol
from backend._common.state import register_session
from backend.jsonl.jsonl_predicates import AGENT_MESSAGE_OPENING, agent_envelope
from backend.routes.agent_messages import relayed_envelope
from backend.tab_stop.alert_words import stop_notice
from backend.tab_stop.stop_reason import stops
from backend.tests.async_run import run
from backend.tests.error_resume.samples import prompt
from backend.tests.tab_stop.samples import answer_row, login_row


@pytest.fixture
def env(tmp_path, monkeypatch, isolated_state, agent_folder):
    env = SimpleNamespace(now=time.time(), records={}, pushed=[], tmp_path=tmp_path)
    monkeypatch.setattr(sensors.jsonl_watcher, "get_jsonl_for", env.records.get)

    async def _push(message, title=None, session_id=None, **kw):
        env.pushed.append({"body": message, "title": title, "url": kw.get("url")})
    monkeypatch.setattr("backend.push.push.broadcast_push", _push)
    monkeypatch.setattr(patrol, "broadcast_push", _push, raising=False)
    monkeypatch.setattr(error_patrol, "broadcast_push", _push)
    monkeypatch.setattr(error_patrol, "read_all_rate_limits_tail", lambda: [])
    return env


@pytest.fixture
def sent(monkeypatch):
    """The messages the client sends in a stopped tab's name: (to, text, sender)."""
    calls = []

    async def _deliver(to, text, *, sender=None, **_kw):
        calls.append((to, text, sender))
        return {"ok": True}
    monkeypatch.setattr("backend.routes.agent_messages.deliver_agent_message", _deliver)
    return calls


def envelope_of(session: str, text: str) -> str:
    return agent_envelope(AGENT_MESSAGE_OPENING, "tools", session, text)


def _tab(env, title: str, *rows: dict):
    tab = register_session("agent_a", title=title)
    env.records[tab.id] = env.tmp_path / f"{tab.id}.jsonl"
    env.records[tab.id].touch()
    _append(env, tab, *rows)
    return tab


def _append(env, tab, *rows: dict) -> None:
    with env.records[tab.id].open("a") as fh:
        fh.write("".join(json.dumps(row) + "\n" for row in rows))


def _stopped(env, title: str, at: float):
    return _tab(env, title, prompt("go", at - 10), login_row(f"e-{title}", at))


def _look(env, now: float) -> None:
    run(error_patrol.tick())
    run(patrol.tick(now))


def test_four_tabs_of_one_login_are_told_once(env):
    start = env.now - 9000
    for number, after in enumerate((0, 600, 4000, 8900)):
        _stopped(env, f"tab{number}", start + after)
        _look(env, start + after + 60)
    assert len(env.pushed) == 1


def test_a_login_that_worked_again_and_ended_again_is_told_again(env):
    first = _stopped(env, "first", env.now - 1000)
    _look(env, env.now - 900)
    _append(env, first, prompt("after /login", env.now - 800), answer_row(env.now - 790))
    _look(env, env.now - 700)
    _stopped(env, "second", env.now - 100)
    _look(env, env.now)
    assert [push["title"] for push in env.pushed] == ["Claude のログインが切れています"] * 2


def test_a_row_claude_code_wrote_itself_does_not_say_the_login_works(env):
    first = _stopped(env, "first", env.now - 1000)
    _look(env, env.now - 900)
    synthetic = answer_row(env.now - 800, "No response requested.")
    synthetic["message"]["model"] = "<synthetic>"
    _append(env, first, prompt("go on", env.now - 850), synthetic)
    _stopped(env, "second", env.now - 100)
    _look(env, env.now)
    assert len(env.pushed) == 1


def test_the_push_names_the_account_and_the_tab_and_opens_the_tab(env):
    tab = _stopped(env, "notes", env.now - 100)
    _look(env, env.now)
    assert env.pushed == [{"body": "個人: 「notes」が止まっています。/login してください", "title": "Claude のログインが切れています",
                           "url": f"/?ses={tab.id}"}]


def test_each_login_is_told_on_its_own(env, monkeypatch):
    monkeypatch.setattr(patrol, "read_logins", lambda: {"personal": "one", "work": "two"})
    _stopped(env, "mine", env.now - 100)
    _stopped(env, "theirs", env.now - 90).account_id = "work"
    _look(env, env.now)
    assert len(env.pushed) == 2


def _two_logins(monkeypatch) -> None:
    monkeypatch.setattr(patrol, "read_logins", lambda: {"personal": "one", "work": "two"})


def test_a_stopped_tab_moved_to_another_login_is_not_told_again(env, monkeypatch):
    _two_logins(monkeypatch)
    _stopped(env, "first", env.now - 200)
    second = _stopped(env, "second", env.now - 190)
    _look(env, env.now - 100)
    second.account_id = "work"
    _look(env, env.now)
    assert len(env.pushed) == 1


def test_a_missing_model_is_told_though_other_tabs_of_the_login_answer(env):
    row = {**login_row("e1", env.now - 100), "error": "model_not_found"}
    _tab(env, "notes", prompt("go", env.now - 110), row)
    _tab(env, "other", prompt("go", env.now - 90), answer_row(env.now - 80))
    _look(env, env.now)
    assert len(env.pushed) == 1


def test_an_answer_of_a_turn_begun_before_the_error_does_not_say_the_login_works(env):
    _tab(env, "long", prompt("go", env.now - 200), answer_row(env.now - 95))
    _stopped(env, "notes", env.now - 100)
    _look(env, env.now)
    assert len(env.pushed) == 1


def test_a_late_answer_of_an_older_turn_does_not_end_what_was_told(env):
    long = _tab(env, "long", prompt("go", env.now - 500))
    _stopped(env, "first", env.now - 400)
    _look(env, env.now - 300)
    _append(env, long, answer_row(env.now - 200))
    _stopped(env, "second", env.now - 100)
    _look(env, env.now)
    assert len(env.pushed) == 1


def test_a_tab_moved_to_the_stopped_login_does_not_bring_its_answers_along(env, monkeypatch):
    _two_logins(monkeypatch)
    _stopped(env, "first", env.now - 400)
    moved = _tab(env, "moved")
    moved.account_id = "work"
    _look(env, env.now - 300)
    _append(env, moved, prompt("go", env.now - 260), answer_row(env.now - 250))
    _look(env, env.now - 200)
    moved.account_id = "personal"
    _look(env, env.now - 150)
    _stopped(env, "second", env.now - 100)
    _look(env, env.now)
    assert len(env.pushed) == 1


@pytest.mark.parametrize("age", [5, 2 * 60 * 60])
def test_a_stop_too_fresh_or_too_old_is_not_told(env, age):
    _stopped(env, "notes", env.now - age)
    _look(env, env.now)
    assert env.pushed == []


def test_a_tab_that_went_on_after_the_error_is_not_told(env):
    tab = _stopped(env, "notes", env.now - 100)
    _append(env, tab, prompt("go on", env.now - 50))
    _look(env, env.now)
    assert env.pushed == []


@pytest.mark.parametrize("error, extra, title", [
    ("billing_error", {}, "支払いの誤りで止まっています"),
    ("oauth_org_not_allowed", {}, "組織の許可が無く止まっています"),
    ("model_not_found", {}, "model が使えず止まっています"),
    ("max_output_tokens", {}, "出力の上限で止まりました"),
    ("server_error", {"apiError": "tls_cert_error"}, "証明書か中継の設定で止まっています"),
])
def test_the_other_errors_no_message_gets_past_are_told_the_same_way(env, error, extra, title):
    row = {**login_row("e1", env.now - 100), "error": error, **extra}
    _tab(env, "notes", prompt("go", env.now - 110), row)
    _look(env, env.now)
    assert [push["title"] for push in env.pushed] == [title]


def test_the_sender_of_the_message_that_met_the_stop_is_told_once(env, sent):
    for number, at in enumerate((env.now - 300, env.now - 200)):
        # as Claude Code records a message of several lines typed into the terminal
        words = f'\n<pasted_content id="1a2b">\n{relayed_envelope("laptop", "Deck", "ses_far", "please check")}\n</pasted_content id="1a2b">'
        _tab(env, f"tab{number}", prompt(words, at - 10), login_row(f"e{number}", at))
        _look(env, at + 60)
    [(to, text, sender)] = sent
    assert to == "laptop:ses_far" and '<tab-stopped kind="login">' in text and sender in env.records


def test_a_notice_of_a_stop_is_not_answered_with_another(env, sent):
    words = relayed_envelope("laptop", "Deck", "ses_far", stop_notice("ses_far", "login"))
    _tab(env, "notes", prompt(words, env.now - 110), login_row("e1", env.now - 100))
    _look(env, env.now)
    assert sent == []


def test_a_sender_on_the_same_stopped_login_is_not_woken(env, sent):
    quiet = _tab(env, "sender")
    words = envelope_of(quiet.id, "please check")
    _tab(env, "notes", prompt(words, env.now - 110), login_row("e1", env.now - 100))
    _look(env, env.now)
    assert sent == [] and len(env.pushed) == 1


def test_a_stop_is_readable_for_the_row_that_shows_it(env):
    stopped = _stopped(env, "notes", env.now - 100)
    held = _tab(env, "held")
    held.held_at = env.now - 50
    fine = _tab(env, "fine", prompt("go", env.now - 20), answer_row(env.now - 10))
    assert {tab: stop.kind for tab, stop in stops().items()} == {stopped.id: "login", held.id: "hold_line"}
    assert fine.id not in stops()
