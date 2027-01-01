"""An agent bound to another (`agents.<id>.account_with`): its tabs take that agent's account, move with its switch and
are counted in its row; a binding that cannot be used is left out alone and said.

The made-up setup of `test_agent_switch.py` with two agents a program asks (`role_one`, `role_two`) and one it does not
ask (`helper`) bound to `alpha`.
"""
from __future__ import annotations

import json
import logging

import pytest

import backend._common.config as config_mod
from backend._common.agent_roles import account_bindings
from backend._common.state import SleepMark
from backend.accounts import account_kept, agent_switch, tier_accounts
from backend.accounts.tier_account_settings import account_owners, problems, read_table, switchable_agents
from backend.deck.doors.holder_accounts import HolderAccounts
from backend.routes import accounts as accounts_route
from backend.routes import sessions as sessions_mod
from backend.settings import settings_view
from backend.tests.accounts.test_agent_switch import Env, _agent, counts, pair
from backend.tests.accounts.test_tier_accounts import SECRET, TOP, mark
from backend.tier_tabs import tier_tabs

BOUND = ("role_one", "role_two", "helper")


class BoundEnv(Env):
    def __init__(self, monkeypatch, tmp_path, state):
        for name in BOUND:
            (tmp_path / name).mkdir()
        super().__init__(monkeypatch, tmp_path, state)
        self.folders.update({name: tmp_path / name for name in BOUND})
        for account in self.trust_files:
            self.trust(account, *self.folders.values())

    def configure(self, tier_accounts_table: dict, *, bound: dict | None = None, **_unused) -> None:
        bound = dict.fromkeys(BOUND, "alpha") if bound is None else bound
        folder = self.tmp
        agents = {"alpha": _agent(folder / "alpha", child_agent="alpha_child", account_switch=True),
                  "alpha_child": _agent(folder / "alpha"),
                  "beta": _agent(folder / "beta", account_switch=True),
                  "role_one": _agent(folder / "role_one", ask=True), "role_two": _agent(folder / "role_two", ask=True),
                  "helper": _agent(folder / "helper")}
        for name, owner in bound.items():
            agents[name]["account_with"] = owner
        self.path.write_text(json.dumps({
            "uploads_tmp": str(folder / "uploads"), "agents": agents,
            "accounts": {"personal": {"display_name": "Personal", "env": {}},
                         "work": {"display_name": "Work", "env": {"CLAUDE_CONFIG_DIR": str(folder / "work")}}},
            **({"tier_accounts": tier_accounts_table} if tier_accounts_table else {}),
        }, indent=2))
        config_mod.get_config.cache_clear()

    def row_of_switch(self, agent: str = "alpha") -> dict:
        shown = settings_view._account_switch_view()["agents"]
        return next(entry for entry in shown if entry["id"] == agent)


@pytest.fixture
def env(monkeypatch, tmp_path, isolated_state) -> BoundEnv:
    return BoundEnv(monkeypatch, tmp_path, isolated_state)


def asleep() -> SleepMark:
    return SleepMark(claude_sid="gone", record="/nowhere/gone.jsonl", slept_at=1, account_id="personal")


# --- the rows of the table of cases (design 41.5) ---

def test_a_sleeping_tab_of_a_bound_agent_gets_the_account_and_moves_when_woken(env):
    tab = env.tab("ses_role", "role_one", account_id="personal", sleep=asleep())
    assert env.applied("work") == counts(moving=1, asleep=1)
    assert pair(tab) == ("personal", "work") and tab.moves_at_break is True and tab.moves_now is False


def test_the_tabs_of_a_bound_agent_that_are_awake_are_handed_to_the_mover(env):
    env.tab("ses_one", "role_one")
    env.tab("ses_two", "role_two")
    env.tab("ses_own", "alpha")
    assert env.applied("work") == counts(moving=3)
    assert sorted(env.queued[0][0]) == ["ses_one", "ses_own", "ses_two"]


def test_a_pinned_tab_of_a_bound_agent_is_left_and_counted(env):
    pinned = env.tab("ses_role", "role_one", account_pinned=True)
    assert env.applied("work") == counts(pinned=1)
    assert pair(pinned) == ("personal", None)


def test_the_switch_of_another_agent_leaves_the_bound_tabs(env):
    role = env.tab("ses_role", "role_one")
    env.tab("ses_beta", "beta")
    assert env.applied("work", "beta") == counts(moving=1)
    assert pair(role) == ("personal", None)


@pytest.mark.parametrize("untrusted", ["role_two", "helper"])
def test_a_bound_folder_that_is_not_trusted_refuses_the_whole_switch_and_is_named(env, untrusted):
    own, role = env.tab("ses_own"), env.tab("ses_role", "role_one")
    env.trust("work", *(folder for name, folder in env.folders.items() if name != untrusted))
    answer = env.switch("work")
    assert answer.status_code == 409
    assert answer.json()["detail"]["code"] == "account_switch_untrusted"
    assert answer.json()["detail"]["params"] == {"agents": untrusted.upper()}
    assert pair(own) == pair(role) == ("personal", None)
    assert env.written() == {} and env.queued == []


def test_without_a_binding_the_bound_agents_are_left_as_before(env):
    env.configure({}, bound={})
    role = env.tab("ses_role", "role_one")
    env.tab("ses_own")
    assert env.applied("work") == counts(moving=1)
    assert pair(role) == ("personal", None)
    assert "bound_left" not in env.row_of_switch()


# --- which account a bound tab takes ---

def test_the_rows_and_the_default_do_not_speak_for_a_bound_agent_a_program_asks(env):
    env.configure({"default": {"parent": "personal", "child": "personal"},
                   "tiers": {mark(TOP): {"label": "C", "parent": "personal", "child": "personal"}},
                   "agents": {"alpha": {"account": "work"}}})
    role = env.tab("ses_role", "role_one", tier=TOP)
    helper = env.tab("ses_helper", "helper", tier=TOP)
    table = read_table()
    assert tier_accounts.home_for(role, table) == "work"
    assert tier_accounts.home_for(helper, table) == "personal"           # its tier has a row, as for any agent


def test_a_switch_leaves_a_bound_tab_of_a_tier_with_a_row_only_when_the_rows_speak_for_it(env):
    env.configure({"tiers": {mark(TOP): {"label": "C", "parent": "personal", "child": "personal"}}})
    env.tab("ses_role", "role_one", tier=TOP)
    env.tab("ses_helper", "helper", tier=TOP)
    assert env.applied("work") == counts(moving=1, by_row=1)


def test_with_no_account_for_the_owner_nothing_changes(env):
    env.configure({"default": {"parent": "work", "child": "work"}})
    role = env.tab("ses_role", "role_one")
    table = read_table()
    assert table.agents == {} and table.bound == {}
    assert not tier_accounts.speaks_for(role, table)
    assert tier_accounts.apply_to_tabs().rewritten == 0


def test_a_write_of_the_table_puts_the_owners_account_on_the_bound_tabs(env):
    env.configure({"agents": {"alpha": {"account": "work"}}})
    role = env.tab("ses_role", "role_one")
    tier_accounts.apply_to_tabs()
    assert pair(role) == ("personal", "work")


def test_a_new_tab_of_a_bound_agent_starts_on_the_owners_account(env, monkeypatch):
    env.configure({"agents": {"alpha": {"account": "work"}}})
    created = []

    async def start(_session_id):
        return None
    monkeypatch.setattr(sessions_mod, "ensure_pty_session_for", start, raising=False)
    real = sessions_mod.register_session

    def register(*args, **kwargs):
        created.append(kwargs.get("account_id"))
        return real(*args, **kwargs)
    monkeypatch.setattr(sessions_mod, "register_session", register)
    from fastapi import FastAPI  # noqa: PLC0415
    from starlette.testclient import TestClient  # noqa: PLC0415
    app = FastAPI()
    app.include_router(sessions_mod.router)
    with TestClient(app) as client:
        assert client.post("/sessions", json={"agent_id": "role_one", "title": "t"}).status_code == 200
    assert created == ["work"]


def test_the_other_readers_of_an_agents_account_give_the_owners(env):
    env.configure({"agents": {"alpha": {"account": "work"}}})
    shown = {entry["id"]: entry.get("account") for entry in accounts_route.list_agents()}
    assert shown["role_one"] == shown["helper"] == "work" and shown["beta"] is None
    assert tier_tabs.account_of_new_tab("helper", TOP) == "work"
    assert HolderAccounts.read().of("role_one:normal") == ("work", "work")
    assert read_table().for_tier(None, "role_one").parent == "work"
    assert account_kept.kept_account(env.tab("ses_role", "role_one", tier=TOP)) is None


def test_the_settings_show_and_keep_only_the_owners_entry(env):
    env.configure({"agents": {"alpha": {"account": "work"}}})
    env.tab("ses_own")
    assert settings_view._tier_accounts_view()["agents"] == {"alpha": {"account": "work"}}
    assert env.applied("personal") is not None
    assert env.written()["agents"] == {"alpha": {"account": "personal"}}


# --- the row of the owner ---

def test_a_bound_agent_has_no_row_and_its_tabs_are_counted_in_the_owners(env):
    env.tab("ses_own")
    env.tab("ses_role", "role_one")
    env.tab("ses_helper", "helper")
    assert switchable_agents(config_mod.AGENTS) == ["alpha", "beta"]
    assert env.row_of_switch()["tabs"] == {"personal": 3}


def test_bound_tabs_left_on_another_account_are_counted_for_the_press_of_the_current_one(env):
    env.configure({"agents": {"alpha": {"account": "work"}},
                   "tiers": {mark(TOP): {"label": "C", "parent": "personal", "child": "personal"}}})
    env.tab("ses_role", "role_one")
    env.tab("ses_asleep", "role_two", sleep=asleep())
    env.tab("ses_pinned", "role_one", account_pinned=True)
    env.tab("ses_rowed", "helper", tier=TOP)
    env.tab("ses_named", "helper", account_named=True, child=True)
    env.tab("ses_own", "alpha", child=True, account_named=True)
    assert env.row_of_switch()["account"] == "work"
    assert env.row_of_switch()["bound_left"] == 2

    assert env.applied("work")["moving"] >= 2                          # the press of the current account
    assert "bound_left" not in env.row_of_switch()
    assert agent_switch.count_bound_left("alpha", "work") == 0


# --- bindings that cannot be used ---

@pytest.mark.parametrize(("bound", "left_out"), [
    ({"role_one": "nobody"}, ["role_one"]),
    ({"role_one": ["alpha"]}, ["role_one"]),
    ({"role_one": "role_one"}, ["role_one"]),
    ({"role_one": "alpha_child"}, ["role_one"]),
    ({"alpha_child": "beta"}, ["alpha_child"]),
    ({"role_one": "role_two", "role_two": "alpha"}, ["role_one"]),
    ({"role_one": "role_two", "role_two": "role_one"}, ["role_one", "role_two"]),
])
def test_a_binding_that_cannot_be_used_is_left_out_alone_and_said(env, bound, left_out):
    env.configure({}, bound={"helper": "alpha", **bound})
    used, why = account_bindings(config_mod.AGENTS)
    assert used["helper"] == "alpha" and not set(left_out) & set(used)
    assert [line.split(":")[0] for line in why] == [f"agents.{name}.account_with" for name in left_out]
    assert problems(config_mod.get_config()) == why
    assert "helper" not in account_owners(config_mod.AGENTS) and set(left_out) - {"alpha_child"} <= set(
        account_owners(config_mod.AGENTS))


def test_an_entry_of_its_own_for_a_bound_agent_is_not_used(env):
    env.configure({"agents": {"alpha": {"account": "work"}, "role_one": {"account": "personal"}}})
    assert read_table().for_tier(None, "role_one").parent == "work"
    assert [line.split(":")[0] for line in problems(config_mod.get_config())] == ["tier_accounts.agents.role_one"]


def test_the_start_of_the_backend_logs_the_bindings_that_cannot_be_used_and_no_path(env, caplog):
    env.configure({}, bound={"role_one": str(env.tmp / SECRET)})
    with caplog.at_level(logging.WARNING, logger="backend._common.config"):
        config_mod.validate_runtime_paths()
    said = [record.getMessage() for record in caplog.records if "account_with" in record.getMessage()]
    assert len(said) == 1 and "agents.role_one.account_with" in said[0] and SECRET not in said[0]
