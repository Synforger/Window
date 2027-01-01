"""The tabs a switch of a whole agent wrote (`accounts/agent_switch.py`) are moved by the patrol as the ones a write of
the table of accounts by tier wrote: at the next look when they are at a break, at their next break when they answer, and
before the first start when they have no claude and no conversation. No account has a fallback here.

The switch is the real one and the move is the real one (the fixture of `conftest.py`).
"""
from __future__ import annotations

import pytest

import backend._common.config as config
import backend.account_fallback.fallback_patrol as patrol
import backend.account_hold.new_conversation_account as unstarted
import backend.accounts.account_move as account_move
from backend.accounts.agent_switch import switch_tabs
from backend.tests.account_fallback.conftest import env, usage_row  # noqa: F401  (= the fixture of these tests)
from backend.tests.async_run import run
from backend.tests.limit_samples import use_accounts


@pytest.fixture
def switched(env, monkeypatch):  # noqa: F811
    """`env.switch(account)` gives the agent of `env.tab` (on personal) that account and writes it onto its tabs."""
    use_accounts(monkeypatch, {"personal": {"env": {}}, "work": {"env": {"CLAUDE_CONFIG_DIR": "/nonexistent-work"}}})
    monkeypatch.setattr(config, "AGENTS", {env.tab.agent_id: {"cwd": "/work/cwd", "launcher": True}}, raising=False)
    env.tab.account_id, env.tab.fallback_from = "personal", None
    env.rows = [usage_row(five=10)]

    def switch(account: str):
        merged = {**config.get_config(), "agents": config.AGENTS,
                  "tier_accounts": {"agents": {env.tab.agent_id: {"account": account}}}}

        def get_config() -> dict:
            return merged
        get_config.cache_clear = lambda: None
        monkeypatch.setattr(config, "get_config", get_config)
        return switch_tabs([env.tab.agent_id], account)
    env.switch = switch
    return env


def test_a_tab_at_a_break_moves_at_the_next_look_though_its_cache_is_warm(switched):
    assert switched.switch("work").moving == 1
    assert run(patrol.tick(counts=False)) == [switched.tab.id]
    assert (switched.tab.account_id, switched.tab.fallback_from) == ("work", None)
    assert switched.sent == []


def test_a_tab_that_is_answering_moves_at_its_next_break(switched):
    switched.blocked_by = ("turn_open",)
    switched.switch("work")
    assert run(patrol.tick()) == [] and switched.tab.account_id == "personal"
    assert run(patrol.tick()) == []
    assert [text for _sid, text in switched.sent if 'phase="pause"' in text]         # asked to come to a break
    switched.blocked_by = ()
    assert run(patrol.tick()) == [switched.tab.id] and switched.tab.account_id == "work"


def test_a_tab_with_no_claude_and_no_conversation_is_written_onto_the_account(switched, monkeypatch):
    for module in (unstarted, account_move):
        monkeypatch.setattr(module, "holds_no_conversation", lambda _sid, _meta: True)
    monkeypatch.setattr(unstarted, "claude_pid_in_pane", lambda _sid: None)
    monkeypatch.setattr(unstarted, "tmux_pane_pids", lambda _sid: [])
    monkeypatch.setattr(unstarted, "kill_tmux_session", lambda _sid: False)
    monkeypatch.setattr(unstarted, "read_all_rate_limits_tail", lambda: switched.rows)
    monkeypatch.setattr(account_move, "save_sessions_meta", lambda: None)
    switched.switch("work")
    assert run(patrol.tick()) == [switched.tab.id]
    assert (switched.tab.account_id, switched.tab.fallback_from) == ("work", None)
    assert switched.events == [] and switched.sent == []
