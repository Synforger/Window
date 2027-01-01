"""The switch of every tab of an agent to an account (`POST /settings/tier-accounts/agents`, `accounts/agent_switch.py`):
which tabs it writes and which it leaves, what stays chosen afterwards, what it refuses, and how the table with accounts
by agent is read and written.

No tmux and no claude: the sign-in is answered by the test, and the trust of a folder by `.claude.json` files under the
test's own folder.
"""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

import backend._common.config as config_mod
from backend._common.state import SessionDef, SleepMark
from backend.accounts import agent_switch, switch_mover, switch_readiness, tier_accounts
from backend.accounts.tier_account_settings import read_table
from backend.error_resume.login_judgement import FolderLogin
from backend.routes import accounts as accounts_route
from backend.routes import child_sessions
from backend.routes import sessions as sessions_mod
from backend.routes import settings as settings_route
from backend.tests.accounts.test_tier_accounts import SECRET, TOP, mark
from backend.tier_tabs import tier_tabs

DOOR = "/settings/tier-accounts/agents"


def _agent(folder, **fields) -> dict:
    return {"cwd": str(folder), "display_name": folder.name.upper(), "launch_alias": "a", "launcher": True, **fields}


class Env:
    """Two agents that can be switched (each with an agent of its own for child tabs), one a program asks, and the two
    accounts, each with the folders of the agents trusted. The moves the door starts are only recorded (`env.queued`;
    the mover has its own tests)."""

    def __init__(self, monkeypatch, tmp_path, state):
        self.state, self.tmp = state, tmp_path
        self.path = tmp_path / "config.json"
        self.folders = {name: tmp_path / name for name in ("alpha", "beta", "asked")}
        for folder in self.folders.values():
            folder.mkdir()
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        (tmp_path / "home").mkdir()
        (tmp_path / "work").mkdir()
        self.trust_files = {"personal": tmp_path / "home" / ".claude.json", "work": tmp_path / "work" / ".claude.json"}
        for account in self.trust_files:
            self.trust(account, *self.folders.values())
        self.login = FolderLogin(True)

        async def login_of(_account, _now, *, max_age_sec):
            return self.login
        monkeypatch.setattr(switch_readiness, "login_of", login_of)
        self.queued: list[tuple[list[str], str | None, list[str]]] = []
        monkeypatch.setattr(settings_route, "start_moves", lambda ids, *, requester=None, sleeping=():
                            self.queued.append((ids, requester, list(sleeping))))
        monkeypatch.setattr(switch_mover, "_progress", None)
        self.configure({})
        monkeypatch.setattr(config_mod, "CONFIG_PATH", self.path)
        config_mod.get_config.cache_clear()

    def configure(self, tier_accounts_table: dict, *, named: bool = True, asked_named: bool = False) -> None:
        alpha, beta, asked = self.folders.values()
        switch = {"account_switch": True} if named else {}
        self.path.write_text(json.dumps({
            "uploads_tmp": str(self.tmp / "uploads"),
            "agents": {"alpha": _agent(alpha, child_agent="alpha_child", **switch), "alpha_child": _agent(alpha),
                       "beta": _agent(beta, child_agent="beta_child", **switch), "beta_child": _agent(beta),
                       "asked": _agent(asked, ask=True, **(switch if asked_named else {}))},
            "accounts": {"personal": {"display_name": "Personal", "env": {}},
                         "work": {"display_name": "Work", "env": {"CLAUDE_CONFIG_DIR": str(self.tmp / "work")}}},
            **({"tier_accounts": tier_accounts_table} if tier_accounts_table else {}),
        }, indent=2))
        config_mod.get_config.cache_clear()

    def trust(self, account: str, *folders) -> None:
        self.trust_files[account].write_text(json.dumps(
            {"projects": {str(folder): {"hasTrustDialogAccepted": True} for folder in folders}}))

    def tab(self, sid: str, agent: str = "alpha", tier: str | None = "normal", **fields) -> SessionDef:
        fields.setdefault("account_id", "personal")
        meta = SessionDef(id=sid, agent_id=agent, title=f"title of {sid}", created_at=0, tier=tier, **fields)
        self.state.sessions_meta[sid] = meta
        return meta

    def client(self) -> TestClient:
        app = FastAPI()
        app.include_router(settings_route.router)
        return TestClient(app)

    def switch(self, account: str, *agents: str, **more):
        with self.client() as client:
            return client.post(DOOR, json={"agents": list(agents or ("alpha",)), "account": account, **more})

    def applied(self, account: str, *agents: str) -> dict:
        answer = self.switch(account, *agents)
        assert answer.status_code == 200, answer.text
        return answer.json()["applied"]

    def written(self) -> dict:
        return json.loads(self.path.read_text()).get("tier_accounts", {})


@pytest.fixture
def env(monkeypatch, tmp_path, isolated_state) -> Env:
    return Env(monkeypatch, tmp_path, isolated_state)


def counts(moving=0, staying=0, pinned=0, by_row=0, asleep=0) -> dict:
    return {"moving": moving, "staying": staying, "pinned": pinned, "by_row": by_row, "asleep": asleep}


def pair(meta: SessionDef) -> tuple[str | None, str | None]:
    """(the account the tab runs on, the one it belongs to while it runs elsewhere)."""
    return meta.account_id, meta.fallback_from


# --- the rows of the table of cases (design 41.3) ---

def test_a_tab_of_a_tier_with_a_row_is_left_and_counted(env):
    env.configure({"tiers": {mark(TOP): {"label": "C", "parent": "personal", "child": "personal"}}})
    row_tab, plain = env.tab("ses_row", tier=TOP, child_account="personal"), env.tab("ses_plain")
    assert env.applied("work") == counts(moving=1, by_row=1)
    assert pair(row_tab) == ("personal", None) and row_tab.child_account == "personal"
    assert pair(plain) == ("personal", "work") and plain.moves_at_break is True


def test_a_pinned_tab_is_left_and_counted(env):
    pinned = env.tab("ses_pinned", account_pinned=True, account_named=True)
    assert env.applied("work") == counts(pinned=1)
    assert pair(pinned) == ("personal", None) and pinned.account_pinned and pinned.account_named


def test_a_sleeping_tab_gets_the_account_it_belongs_to_and_keeps_the_conversation_it_sleeps_on(env):
    asleep = env.tab("ses_asleep", sleep=SleepMark(claude_sid="c", record="/r/c.jsonl", slept_at=1, account_id="personal"))
    assert env.applied("work") == counts(moving=1, asleep=1)
    assert pair(asleep) == ("personal", "work") and asleep.sleeping_claude_sid() == "c"
    assert env.queued == [([], None, ["ses_asleep"])] and asleep.moves_now is False    # it moves when it is woken
    with env.client() as client:                  # it is counted where it wakes
        assert client.get("/settings").json()["account_switch"]["agents"][0]["tabs"] == {"work": 1}
    assert env.state._load_sessions_meta()["ses_asleep"].fallback_from == "work"


def test_a_tab_of_unknown_tier_moves_too(env):
    unknown = env.tab("ses_unknown", tier=None, account_id=None)
    assert env.applied("work") == counts(moving=1)
    assert pair(unknown) == (None, "work")


def test_the_tabs_to_move_are_marked_and_handed_to_the_mover_with_the_one_that_asked(env):
    env.tab("ses_a"), env.tab("ses_b", account_id="work")
    assert env.switch("work", requester="ses_a").json()["applied"] == counts(moving=1, staying=1)
    assert env.queued == [(["ses_a"], "ses_a", [])]
    assert env.state._load_sessions_meta()["ses_a"].moves_now is True


def test_a_tab_already_on_the_account_is_not_changed_and_loses_the_mark_to_move(env):
    there = env.tab("ses_there", account_id="work", fallback_from="personal", moves_at_break=True)
    assert env.applied("work") == counts(staying=1)
    assert pair(there) == ("work", None) and there.moves_at_break is False


def test_the_reverse_switch_before_a_tab_moved_takes_the_mark_off(env):
    tab = env.tab("ses_tab")
    env.applied("work")
    assert env.applied("personal") == counts(staying=1)
    assert pair(tab) == ("personal", None) and tab.moves_at_break is False


def test_every_child_tab_moves_whoever_named_its_account(env):
    env.tab("ses_parent", child_account="personal")
    children = [
        env.tab("ses_plain", "alpha_child", child=True, parent_id="ses_parent", parent_home="personal"),
        env.tab("ses_named", "alpha_child", child=True, parent_id="ses_parent", parent_home="personal",
                account_named=True),
        env.tab("ses_orphan", "alpha_child", child=True, parent_id="ses_gone", parent_home="personal"),
        env.tab("ses_old", "alpha_child", child=True, parent_id="ses_parent"),
        env.tab("ses_fork", "alpha_child", parent_id="ses_named", parent_home="personal"),
    ]
    assert env.applied("work") == counts(moving=6)
    assert [pair(meta) for meta in children] == [("personal", "work")] * 5
    assert not any(meta.account_named for meta in children)
    assert env.state.sessions_meta["ses_parent"].child_account is None


def test_the_agent_a_program_asks_moves_when_named_and_the_rows_do_not_speak_for_it(env):
    env.configure({"tiers": {mark(TOP): {"label": "C", "parent": "personal", "child": "personal"}}}, asked_named=True)
    asked = env.tab("ses_asked", "asked", tier=TOP)
    assert env.applied("work") == counts()
    assert pair(asked) == ("personal", None)
    assert env.applied("work", "asked") == counts(moving=1)
    assert pair(asked) == ("personal", "work")


def test_the_agent_a_program_asks_is_not_offered_until_it_is_named(env):
    assert env.switch("work", "asked").json()["detail"]["code"] == "account_switch_unknown_agent"


# --- the other agent, both, and back ---

def test_one_agent_moves_without_the_other_then_both_move_and_come_back(env):
    mine = [env.tab("ses_a"), env.tab("ses_a_child", "alpha_child", child=True, parent_id="ses_a")]
    theirs = [env.tab("ses_b", "beta"),
              env.tab("ses_b_child", "beta_child", child=True, parent_id="ses_b", parent_home="work")]
    before = [meta.to_row() for meta in theirs]
    assert env.applied("work") == counts(moving=2)
    assert [meta.to_row() for meta in theirs] == before
    assert env.applied("work", "alpha", "beta") == counts(moving=4)
    assert env.written()["agents"] == {"alpha": {"account": "work"}, "beta": {"account": "work"}}
    assert env.applied("personal", "alpha", "beta") == counts(staying=4)
    assert [pair(meta) for meta in (*mine, *theirs)] == [("personal", None)] * 4


# --- afterwards ---

def test_a_child_named_after_the_switch_keeps_its_name_through_later_writes(env):
    env.tab("ses_parent")
    env.applied("work")
    named = env.tab("ses_named", "alpha_child", child=True, parent_id="ses_parent", parent_home="work",
                    account_named=True)
    tier_accounts.apply_to_tabs()
    assert pair(named) == ("personal", None)


def test_new_tabs_and_children_take_the_agents_account_unless_a_row_or_a_choice_says_otherwise(env, monkeypatch):
    env.configure({"agents": {"alpha": {"account": "work"}},
                   "tiers": {mark(TOP): {"label": "C", "parent": "personal", "child": "personal"}}})
    assert tier_tabs.account_of_new_tab("alpha", "normal") == "work"
    assert tier_tabs.account_of_new_tab("alpha", TOP) == "personal"
    assert tier_tabs.account_of_new_tab("beta", "normal") is None
    parent = env.tab("ses_parent", account_id="work")
    assert child_sessions._account_of_new_child(parent, None).account == "work"
    assert child_sessions._account_of_new_child(parent, "personal").account == "personal"
    assert {view["id"]: view.get("account") for view in accounts_route.list_agents()}["alpha"] == "work"

    async def no_terminal(_sid, **_kwargs):
        return None
    monkeypatch.setattr("backend.terminal.routes.ensure_pty_session_for", no_terminal)
    made = asyncio.run(sessions_mod.create_session({"agent_id": "alpha"}))
    assert env.state.sessions_meta[made["id"]].account_id == "work"
    chosen = asyncio.run(sessions_mod.create_session({"agent_id": "alpha", "account_id": "personal"}))
    assert env.state.sessions_meta[chosen["id"]].account_id == "personal"


# --- what is refused, and what cannot be told ---

@pytest.mark.parametrize("break_it, code", [
    (lambda env: env.trust("work", env.folders["beta"]), "account_switch_untrusted"),
    (lambda env: setattr(env, "login", FolderLogin(False)), "account_switch_signed_out"),
    (lambda env: setattr(env, "login", FolderLogin(True, 1.0)), "account_switch_signed_out"),
])
def test_a_switch_to_an_account_that_cannot_start_the_agent_writes_nothing(env, break_it, code):
    tab = env.tab("ses_tab", child_account="personal")
    break_it(env)
    answer = env.switch("work")
    assert (answer.status_code, answer.json()["detail"]["code"]) == (409, code)
    assert env.written() == {} and pair(tab) == ("personal", None) and tab.child_account == "personal"


def test_a_folder_below_a_trusted_one_counts_as_trusted(env):
    env.trust("work", env.tmp)
    assert env.switch("work").json()["unchecked"] == []


def test_what_cannot_be_read_refuses_nothing_and_is_said(env):
    env.trust_files["work"].unlink()
    env.login = None
    assert env.switch("work").json()["unchecked"] == ["trust", "login"]


@pytest.mark.parametrize("body, code", [
    ({"agents": ["gamma"], "account": "work"}, "account_switch_unknown_agent"),
    ({"agents": ["alpha_child"], "account": "work"}, "account_switch_unknown_agent"),
    ({"agents": ["alpha"], "account": "nowhere"}, "unknown_account"),
    ({"agents": [], "account": "work"}, "account_switch_bad_request"),
    ({"agents": "alpha", "account": "work"}, "account_switch_bad_request"),
])
def test_a_request_that_names_no_agent_or_account_of_the_settings_is_refused(env, body, code):
    with env.client() as client:
        answer = client.post(DOOR, json=body)
    assert (answer.status_code, answer.json()["detail"]["code"]) == (400, code)
    assert env.written() == {}


def test_an_agent_the_settings_do_not_name_cannot_be_switched_and_the_screen_offers_none(env):
    env.configure({}, named=False)
    assert env.switch("work").json()["detail"]["code"] == "account_switch_unknown_agent"
    with env.client() as client:
        assert client.get("/settings").json()["account_switch"] == {"agents": [], "progress": None}


# --- the settings door and what the screen reads ---

def test_the_accounts_of_agents_survive_the_settings_door(env):
    with env.client() as client:
        saved = client.put("/settings", json={"tier_accounts": {"agents": {"alpha": {"account": "work"}}}})
        assert saved.status_code == 200, saved.text
        assert client.get("/settings").json()["tier_accounts"]["agents"] == {"alpha": {"account": "work"}}
        client.put("/settings", json={"tier_accounts": {"tiers": {mark(TOP): {"label": "C", "parent": "personal",
                                                                              "child": "personal"}}}})
        assert env.written()["agents"] == {"alpha": {"account": "work"}}
        removed = client.put("/settings", json={"tier_accounts": {"agents": {"alpha": None}}})
        assert "agents" not in removed.json()["tier_accounts"]


@pytest.mark.parametrize("agents", [
    {"gamma": {"account": "work"}}, {"alpha_child": {"account": "work"}},
    {"alpha": {"account": "nowhere"}}, {f"tiers/{SECRET}": {"account": "work"}},
])
def test_the_settings_door_refuses_an_unknown_agent_or_account_with_the_reason(env, agents):
    with env.client() as client:
        answer = client.put("/settings", json={"tier_accounts": {"agents": agents}})
    assert answer.status_code == 400
    reasons = answer.json()["detail"]["params"]["reasons"]
    assert reasons and reasons[0].startswith("tier_accounts.agents") and SECRET not in " ".join(reasons)
    assert env.written() == {}


def test_a_table_without_agents_gives_what_it_gave(env):
    env.configure({"default": {"parent": "personal", "child": "personal"}})
    table = read_table()
    assert table.agents == {} and table.for_tier("normal", "alpha") == table.for_tier("normal")


def test_the_screen_reads_each_named_agent_with_its_tabs_by_account(env):
    env.tab("ses_a"), env.tab("ses_a_child", "alpha_child", child=True, parent_id="ses_a", account_id="work")
    env.tab("ses_b", "beta")
    with env.client() as client:
        shown = client.get("/settings").json()["account_switch"]["agents"]
        assert shown == [
            {"id": "alpha", "display_name": "ALPHA", "account": None, "tabs": {"personal": 1, "work": 1}},
            {"id": "beta", "display_name": "BETA", "account": "personal", "tabs": {"personal": 1}}]
        env.applied("work")
        assert client.get("/settings").json()["account_switch"]["agents"][0]["account"] == "work"


def test_the_switch_alone_puts_the_table_on_no_other_tab(env):
    env.configure({"default": {"parent": "personal", "child": "personal"}})
    elsewhere = env.tab("ses_b", "beta", account_id="work")
    agent_switch.switch_tabs(["alpha"], "work")
    assert pair(elsewhere) == ("work", None)
