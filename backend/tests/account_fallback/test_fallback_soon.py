"""The account fallback patrol looks at once when the table of accounts by tier is written, a few tabs side by side
(`fallback_patrol.request_look`, `tick`, `fallback_loop`, `tab_looks.py`, and the doors that ask). The fixtures are
those of `test_fallback_setting_move.py`."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import backend.account_fallback.fallback_patrol as patrol
from backend.account_fallback.tab_looks import TabLooks
from backend._common.state import register_session
from backend.accounts.tier_accounts import Applied
from backend.terminal.receipt import Stage
from backend.tests.account_fallback.conftest import usage_row
from backend.tests.account_fallback.test_fallback_setting_move import (  # noqa: F401  (= the `tiered` fixture)
    ANSWERING, _asks, _pair, tiered)
from backend.tests.async_run import run


async def _until(true, seconds: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while not true():
        assert asyncio.get_running_loop().time() < deadline, "waited in vain"
        await asyncio.sleep(0.01)


async def _end(task: asyncio.Task) -> None:
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


@pytest.fixture(autouse=True)
def records(monkeypatch):
    """What the patrol remembers from one look to the next starts empty."""
    monkeypatch.setattr(patrol, "_seen_answering", set())
    monkeypatch.setattr(patrol, "_seen_held", set())
    monkeypatch.setattr(patrol, "_asked_in_vain", {})


# --- the look that is asked for ---

def test_a_look_asked_for_from_another_thread_moves_the_tab_without_waiting_for_the_interval(tiered):
    tiered.on("personal")
    tiered.save("work")

    async def scenario():
        loop = asyncio.create_task(patrol.fallback_loop(interval_sec=600))
        await asyncio.sleep(0.05)
        await asyncio.to_thread(patrol.request_look)
        await _until(lambda: _pair(tiered) == ("work", None))
        await _end(loop)

    run(scenario())


def test_asking_over_and_over_does_not_put_off_the_look_on_the_interval(monkeypatch):
    rounds = []

    async def tick(counts=True, *, wait=True):
        rounds.append(counts)
        return []
    monkeypatch.setattr(patrol, "tick", tick)

    async def scenario():
        loop = asyncio.create_task(patrol.fallback_loop(interval_sec=0.2))
        for _ in range(20):
            await asyncio.sleep(0.05)
            patrol.request_look()
        await _end(loop)

    run(scenario())
    assert rounds.count(True) >= 3 and rounds.count(False) >= 10


def test_a_setting_written_twice_does_not_bring_the_request_to_pause_closer(tiered):
    tiered.on("personal")
    tiered.save("work")
    tiered.blocked_by = ANSWERING

    for counts in (False, False, True, False, False):
        run(patrol.tick(counts))
    assert _asks(tiered) == []
    run(patrol.tick())                                    # the second look on the interval that finds it answering
    assert len(_asks(tiered)) == 1


def test_a_move_by_a_look_asked_for_forgets_what_the_last_look_saw(tiered):
    tiered.on("personal")
    tiered.save("work")
    tiered.blocked_by = ANSWERING
    run(patrol.tick())
    assert tiered.tab.id in patrol._seen_answering
    tiered.blocked_by = ()
    assert run(patrol.tick(False)) == [tiered.tab.id]
    assert tiered.tab.id not in patrol._seen_answering


# --- side by side ---

def _move_without_a_claude(monkeypatch, fails_for: str | None = None):
    async def move(session_id, account, **_kwargs):
        if session_id == fails_for:
            raise RuntimeError("broken")
        meta = patrol.sessions_meta[session_id]
        meta.account_id, meta.fallback_from = account, None
    monkeypatch.setattr(patrol, "move_tab_account", move)


def test_a_tab_waited_on_for_its_message_holds_no_other_tab_back(tiered, monkeypatch):
    _move_without_a_claude(monkeypatch)
    waiting = register_session("agent_a", "waits", account_id="personal")
    waiting.fallback_from, waiting.moves_at_break, waiting.owes_carry_on = "work", True, True
    tiered.tab.account_id, tiered.tab.fallback_from = "personal", None

    async def scenario():
        released = asyncio.Event()

        async def send(_session_id, _text):
            await released.wait()
            return Stage.DELIVERED
        monkeypatch.setattr(patrol, "send_to_tab", send)
        await patrol.tick(wait=False)
        await _until(lambda: waiting.account_id == "work")        # moved; its message is not taken yet
        tiered.tab.fallback_from, tiered.tab.moves_at_break = "work", True
        await patrol.tick(wait=False)
        await _until(lambda: tiered.tab.account_id == "work")
        assert not released.is_set() and waiting.owes_carry_on
        released.set()
        await _until(lambda: not waiting.owes_carry_on)

    run(scenario())


def test_a_look_that_raises_is_logged_and_the_other_tabs_move(tiered, monkeypatch, caplog):
    broken = register_session("agent_a", "broken", account_id="personal")
    for meta in (broken, tiered.tab):
        meta.account_id, meta.fallback_from, meta.moves_at_break = "personal", "work", True
    _move_without_a_claude(monkeypatch, fails_for=broken.id)
    assert run(patrol.tick()) == [tiered.tab.id]
    assert f"the look at a tab failed session={broken.id}" in caplog.text


def test_a_few_looks_run_at_once_one_for_a_tab_and_a_stop_cancels_them():
    async def scenario():
        looks, running, cancelled = TabLooks(3), [], []

        def look(name):
            async def body(_counts):
                running.append(name)
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.append(name)
                    raise
                return True
            return body
        first = [looks.start(name, look(name)) for name in "abcde"]
        await asyncio.sleep(0.01)
        assert running == ["a", "b", "c"] and all(first)
        assert looks.start("a", look("a")) is None          # under way
        assert looks.start("e", look("e")) is None          # waiting for a place counts as under way
        await looks.cancel()
        assert sorted(cancelled) == ["a", "b", "c"]
        assert looks.start("a", look("a")) is not None
        await looks.cancel()

    run(scenario())


def test_a_tab_still_waiting_for_its_turn_is_looked_at_with_the_newer_round(tiered, monkeypatch):
    for index in range(3):
        register_session("agent_a", f"ahead {index}", account_id="work")
    ids = list(patrol.sessions_meta)
    assert len(ids) == 4
    seen = []

    async def scenario():
        released = asyncio.Event()

        async def look(session_id, rows, now, counts=True):
            seen.append((session_id, rows, counts))
            await released.wait()
            return False
        monkeypatch.setattr(patrol, "_look", look)
        older, newer = [usage_row(five=10)], [usage_row(five=99)]
        tiered.rows = older
        await patrol.tick(True, wait=False)
        await _until(lambda: len(seen) == 3)
        tiered.rows = newer
        await patrol.tick(False, wait=False)
        released.set()
        await _until(lambda: len(seen) == 4)
        assert seen[3] == (ids[3], newer, True)             # the newer rows, and still a look on the interval

    run(scenario())


def test_asking_for_a_look_while_the_loop_closes_is_harmless(monkeypatch):
    def closed(_callback):
        raise RuntimeError("Event loop is closed")
    monkeypatch.setattr(patrol, "_asked", (SimpleNamespace(call_soon_threadsafe=closed), asyncio.Event()))
    patrol.request_look()


def test_stopping_the_patrol_cancels_the_looks_under_way(tiered, monkeypatch):
    seen = []

    async def hangs(session_id, rows, now, counts=True):
        seen.append("started")
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            seen.append("cancelled")
            raise
    monkeypatch.setattr(patrol, "_look", hangs)

    async def scenario():
        loop = asyncio.create_task(patrol.fallback_loop(interval_sec=600))
        await asyncio.sleep(0.01)
        patrol.request_look()
        await _until(lambda: "started" in seen)
        await _end(loop)

    run(scenario())
    assert seen == ["started", "cancelled"]


# --- the doors that ask ---

@pytest.mark.parametrize("applied, asked", [(Applied(rewritten=1), 1), (Applied(busy=1), 1), (Applied(unchanged=3), 0)],
                         ids=["rewritten", "busy", "nothing changed"])
def test_a_write_of_the_table_asks_for_a_look_when_a_tab_has_to_change(monkeypatch, applied, asked):
    import backend.routes.settings as settings_routes  # noqa: PLC0415
    requests = []
    monkeypatch.setattr(settings_routes, "with_above", lambda update, *_args: update)
    monkeypatch.setattr(settings_routes, "read_table", lambda: None)
    monkeypatch.setattr(settings_routes, "tabs_known_above", lambda: None)
    monkeypatch.setattr(settings_routes, "update_settings", lambda _update: None)
    monkeypatch.setattr(settings_routes, "apply_to_tabs", lambda: applied)
    monkeypatch.setattr(settings_routes, "request_look", lambda: requests.append(1))
    settings_routes._write({"tier_accounts": {}})
    assert len(requests) == asked


@pytest.mark.parametrize("runs_on, asked", [("personal", 1), ("work", 0)], ids=["elsewhere", "already there"])
def test_taking_the_pin_off_asks_for_a_look_when_the_tab_runs_elsewhere(tiered, monkeypatch, runs_on, asked):
    import backend.routes.sessions as sessions_routes  # noqa: PLC0415
    requests = []
    monkeypatch.setattr(sessions_routes, "request_look", lambda: requests.append(1))
    tiered.save("work")
    tiered.tab.account_id, tiered.tab.account_pinned = runs_on, True
    tiered.tab.fallback_from = "work" if runs_on != "work" else None
    sessions_routes.patch_session(tiered.tab.id, {"account_pinned": False}, "")
    assert len(requests) == asked
