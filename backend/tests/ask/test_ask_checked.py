"""A question a tab asks with `tabs ask` passes the guard's check before anything reaches the asked tab; a program outside
every tab is not checked. The door runs under uvicorn on a port of its own and `tabs ask` calls it, so the streaming ask
goes its own way through HTTP. The tab, its keys and its record are made up, and the check is a script that refuses two
made-up texts and notes each run."""
from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI

import backend._common.config as config_mod
import backend.routes.ask as ask_routes
from backend._common.state import SessionDef, SleepMark
from backend.ask import ask_turn, limit_watch, screen_watch, turn_waiters
from backend.cli import ask
from backend.tests.ask.conftest import TAB

ASKER = "ses_asker"
# Stand-ins for what a guard stops: a key, and words of a boundary the asked tab may not read.
KEY_SHAPED = "a-made-up-key-" + "0" * 24
OTHER_BOUNDARY = "stand-in-for-words-of-another-boundary"
SAVED = "7565f8b3-672d-46fe-8ad7-7f22afeae9d5"
CURRENT = "0f0f0f0f-0000-4000-8000-000000000001"


def _config(monkeypatch, tmp_path: Path, **values) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"uploads_tmp": str(tmp_path / "uploads"), **values}), encoding="utf-8")
    monkeypatch.setattr(config_mod, "CONFIG_PATH", path)
    config_mod.get_config.cache_clear()


@pytest.fixture
def checks(monkeypatch, tmp_path):
    """The check of the settings. Calling the fixture's value gives the conversation each run was asked about."""
    ran = tmp_path / "ran.txt"
    script = tmp_path / "check.py"
    script.write_text(
        "import sys\n"
        f"open({str(ran)!r}, 'a').write(sys.argv[2] + '\\n')\n"
        "text = open(sys.argv[1], encoding='utf-8').read()\n"
        f"if {KEY_SHAPED!r} in text or {OTHER_BOUNDARY!r} in text:\n"
        "    print('    line 1: stopped here', file=sys.stderr)\n"
        "    print('it carries what the receiver may not read', file=sys.stderr)\n"
        "    sys.exit(1)\n", encoding="utf-8")
    _config(monkeypatch, tmp_path, agent_message_check=[sys.executable, str(script), "{file}", "{session}"])
    return lambda: ran.read_text(encoding="utf-8").splitlines() if ran.exists() else []


@pytest.fixture
def tab(head, monkeypatch, isolated_state):
    """The asked tab of the ask tests, which also notes each wake, and the tab that asks."""
    head.wakes = []

    async def wake(session_id: str) -> bool:
        head.wakes.append(session_id)
        return False
    monkeypatch.setattr(ask_turn, "wake_tab", wake)
    monkeypatch.setattr(turn_waiters, "_stopping", False)
    monkeypatch.setattr(screen_watch, "read_screen", lambda session_id: None)
    monkeypatch.setattr(screen_watch, "read_pasted_counts", lambda session_id: None)
    monkeypatch.setattr(limit_watch, "POLL_SEC", 0.05)
    isolated_state.sessions_meta[ASKER] = SessionDef(id=ASKER, agent_id="agent_a", title="asker", created_at=0)
    head.sessions = isolated_state.sessions_meta
    return head


@pytest.fixture
def tabs_ask(monkeypatch, tmp_path):
    """`tabs ask` of the made-up asked tab, against the door; `sender` is the `PWA_SID` of the caller, None outside every
    tab. → the exit code."""
    app = FastAPI()
    app.include_router(ask_routes.router)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started:
        assert time.monotonic() < deadline, "the door did not start"
        time.sleep(0.01)
    base = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"

    def call(path: str, form: dict, method: str | None = None, timeout: float = 0.0) -> tuple[int, object]:
        request = urllib.request.Request(base + path, data=urllib.parse.urlencode(form).encode(), method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def run(text: str, *options: str, sender: str | None = ASKER) -> int:
        question = tmp_path / "question.txt"
        question.write_text(text, encoding="utf-8")
        if sender is None:
            monkeypatch.delenv("PWA_SID", raising=False)
        else:
            monkeypatch.setenv("PWA_SID", sender)
        return ask.run([TAB, str(question), "--timeout", "30", *options], call, base)
    yield run
    server.should_exit = True
    thread.join(10)


def _nothing_reached(tab) -> bool:
    """Nothing was typed or pressed in the asked tab, it was not woken, and no wait is left on it."""
    return (tab.typed, tab.keys, tab.wakes) == ([], [], []) and TAB not in turn_waiters._waiters


@pytest.mark.parametrize("options", [(), ("--fresh",), ("--resume", SAVED), ("--resume", SAVED, "--fork"), ("--stream",),
                                     ("--stream", "--fresh")])
@pytest.mark.parametrize("text", [KEY_SHAPED, OTHER_BOUNDARY], ids=["key", "boundary"])
def test_a_tab_s_question_the_check_refuses_reaches_nothing(tab, checks, tabs_ask, capsys, text, options):
    assert tabs_ask(f"please read {text}", *options) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "[ask_refused]" in captured.err
    assert "it carries what the receiver may not read\n  line 1: stopped here" in captured.err
    assert _nothing_reached(tab)
    assert len(checks()) == 1


@pytest.mark.parametrize("options, has_record, conversation", [
    ((), True, CURRENT),
    ((), False, f"ask:{TAB}"),
    (("--fresh",), True, f"ask:{TAB}"),
    (("--resume", SAVED), True, SAVED),
    (("--resume", SAVED, "--fork"), False, SAVED),
    (("--stream",), True, CURRENT),
], ids=["current", "no conversation", "fresh", "resume", "fork", "stream"])
def test_the_check_is_asked_about_the_conversation_the_question_goes_into(tab, checks, tabs_ask, tmp_path, options,
                                                                          has_record, conversation):
    if has_record:
        tab.record = tmp_path / f"{CURRENT}.jsonl"
        tab.record.write_text("", encoding="utf-8")
    assert tabs_ask("Describe the tavern.", *options) == 0
    assert checks() == [conversation]
    assert tab.typed[-1][0] == "Describe the tavern."


def test_a_sleeping_tab_with_no_record_is_judged_as_the_conversation_it_slept_in(tab, checks, tabs_ask):
    tab.sessions[TAB] = SessionDef(id=TAB, agent_id="agent_a", title="asked", created_at=0,
                                   sleep=SleepMark(claude_sid=SAVED, record="/gone.jsonl", slept_at=1))
    assert tabs_ask("Describe the tavern.") == 0
    assert checks() == [SAVED]


@pytest.mark.parametrize("options", [(), ("--stream",)], ids=["plain", "stream"])
def test_a_program_outside_every_tab_is_typed_with_no_check_run(tab, checks, tabs_ask, options):
    assert tabs_ask(f"please read {KEY_SHAPED}", *options, sender=None) == 0
    assert checks() == []
    assert tab.typed[-1][0] == f"please read {KEY_SHAPED}"


def test_an_id_that_is_no_tab_of_this_machine_is_refused(tab, checks, tabs_ask, capsys):
    assert tabs_ask("hello", sender="ses_gone") == 1
    assert "[ask_unknown_sender]" in capsys.readouterr().err
    assert _nothing_reached(tab) and checks() == []


def test_a_check_that_cannot_run_asks_nothing(tab, monkeypatch, tmp_path, tabs_ask, capsys):
    _config(monkeypatch, tmp_path, agent_message_check=[str(tmp_path / "missing-program"), "{file}"])
    assert tabs_ask("hello") == 1
    assert "[ask_check_failed]" in capsys.readouterr().err
    assert _nothing_reached(tab)


def test_with_no_check_in_the_settings_a_tab_asks_as_before(tab, monkeypatch, tmp_path, tabs_ask):
    _config(monkeypatch, tmp_path)
    assert tabs_ask("hello") == 0
    assert tab.typed == [("hello", False)]
