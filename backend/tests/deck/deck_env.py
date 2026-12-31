"""The set-up the tests of the doors of Deck share: three tabs (two of the platform's own tiers, one that works in the company's
boundary), two declared books (`personal` with no boundary, `company` with a boundary), the guard's three commands replaced by
`fake_deck_guard.py`, and the tabs' delivery replaced by a list. A test file takes the fixtures with
`from backend.tests.deck.deck_env import deck_env  # noqa: F401`.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

import backend._common.config as config_mod
from backend._common.state import SessionDef
from backend.deck.doors import caller as caller_module
from backend.deck.doors import change_notice, deck_wake, notice_sender, open_books, operator_words, tier_sight
from backend.deck.store.book_declarations import read_declarations
from backend.routes import deck as deck_routes
from backend.terminal import tab_waking
from backend.routes import deck_operator as deck_operator_routes
from backend.routes import deck_operator_calendar as deck_operator_calendar_routes
from backend.routes import deck_peer as deck_peer_routes
from backend.tests.deck.builders import ACTUALS, DO_STORY, ESTIMATES, asked_form

FAKE_GUARD = Path(__file__).with_name("fake_deck_guard.py")
AGENT = "agent_a"
CHILD_AGENT = "agent_sub"
DECK_TIER = "tiers/AP/tiers/Deck"
CLIENT_TIER = "tiers/AP/tiers/Client"
COMPANY_TIER = "tiers/Company"
DECK_TIER_ID = f"{AGENT}:{DECK_TIER}"
CLIENT_TIER_ID = f"{AGENT}:{CLIENT_TIER}"
COMPANY_TIER_ID = f"{AGENT}:{COMPANY_TIER}"
TABS = {"ses_deck": ("deck", DECK_TIER), "ses_client": ("client", CLIENT_TIER), "ses_company": ("company", COMPANY_TIER)}
TAILNET_CLIENT = ("100.64.1.2", 50000)
PUBLIC_CLIENT = ("8.8.8.8", 50000)


class Guard:
    """The fake guard of one test: what it answers (`answer`) and what it was asked (`calls`)."""

    def __init__(self, monkeypatch, tmp_path: Path, **base) -> None:
        self._monkeypatch, self._tmp, self._base = monkeypatch, tmp_path, base
        self.rules_file, self.log_file = tmp_path / "guard-rules.json", tmp_path / "guard.log"
        self.rules: dict = {"log": str(self.log_file)}
        self.rules_file.write_text(json.dumps(self.rules))
        self._write_config()

    def answer(self, **answers: dict) -> None:
        self.rules.update(answers)
        self.rules_file.write_text(json.dumps(self.rules))

    def configure(self, **base) -> None:
        """Write the client's configuration again with `base` added (a machine's name and the other machines it knows)."""
        self._base = {**self._base, **base}
        self._write_config()

    def calls(self, mode: str | None = None) -> list[dict]:
        if not self.log_file.exists():
            return []
        rows = [json.loads(line) for line in self.log_file.read_text().splitlines()]
        return [row for row in rows if mode in (None, row["mode"])]

    def _write_config(self) -> None:
        words = {
            "deck_write_check": [sys.executable, str(FAKE_GUARD), "write", str(self.rules_file), "--to-place", "{place}",
                                 "--text", "{text_file}"],
            "deck_covers_check": [sys.executable, str(FAKE_GUARD), "covers", str(self.rules_file), "--to", "{session}",
                                  "--covers-place", "{place}", "--folder", "{folder}"],
            "deck_roles_check": [sys.executable, str(FAKE_GUARD), "roles", str(self.rules_file), "--folder", "{folder}"],
        }
        path = self._tmp / "config.json"
        path.write_text(json.dumps({"uploads_tmp": str(self._tmp / "uploads"), "deck_books_dir": str(self._tmp / "books"),
                                    **words, **self._base}))
        self._monkeypatch.setattr(config_mod, "CONFIG_PATH", path)
        config_mod.get_config.cache_clear()


def declare_books(root: Path) -> None:
    folder = root / "books"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "personal.txt").write_text(f"personal {root / 'state' / 'personal.sqlite'} {root / 'state'} -\n")
    (folder / "company.txt").write_text(
        f"company {root / 'firm' / 'company.sqlite'} {root / 'firm'} company\n")


@pytest.fixture
def deck_env(isolated_state, tmp_path, monkeypatch):
    """Tabs `ses_deck`, `ses_client` (the platform's tiers) and `ses_company` (works in the company boundary), the books
    `personal` and `company`, the fake guard, and a delivery that only writes down what was sent (`typed`; a tab in `fail` raises)."""
    declare_books(tmp_path)
    guard = Guard(monkeypatch, tmp_path)
    company_place = str(tmp_path / "firm")
    guard.answer(covers={"unreadable": {"conv-ses_deck": [company_place], "conv-ses_client": [company_place]}})
    for tab_id, (title, tier) in TABS.items():
        isolated_state.sessions_meta[tab_id] = SessionDef(id=tab_id, agent_id=AGENT, title=title, created_at=0, tier=tier)
    folders = {"ses_deck": tmp_path / "agents" / "agent_a", "ses_client": tmp_path / "agents" / "agent_a",
               "ses_company": tmp_path / "firm" / "company-tier"}
    monkeypatch.setattr(caller_module, "tier_folder", lambda tab_id: folders.get(tab_id, folders["ses_deck"]))
    monkeypatch.setattr("backend.deck.doors.book_access.session_of", lambda tab_id: f"conv-{tab_id}")
    # The folders of the tiers of the platform's agent are on this machine (a tier whose folder is not here is hidden from a tab that reads it).
    for _title, tier in TABS.values():
        (tmp_path / "tier-folders" / tier).mkdir(parents=True)
    monkeypatch.setattr(tier_sight, "agent_folder_of", lambda agent_id: tmp_path / "tier-folders" if agent_id in (AGENT, CHILD_AGENT) else None)
    monkeypatch.setattr(tier_sight, "session_of", lambda tab_id: f"conv-{tab_id}")
    tier_sight.forget_all()
    typed: list[tuple[str, str]] = []
    fail: dict[str, Exception] = {}

    async def deliver_or_keep(tab_id: str, text: str) -> dict:
        if tab_id in fail:
            raise fail[tab_id]
        typed.append((tab_id, text))
        return {"ok": True}

    monkeypatch.setattr(notice_sender, "deliver_or_keep", deliver_or_keep)
    # A write that says it rests on the operator's last words finds them (a test of the record itself is `test_operator_words.py`).
    monkeypatch.setattr("backend.routes.deck.operator_words_of", lambda tab_id: "go ahead")
    # The changes of Deck the repo declares are read by `mine` once for each tab: a test of Deck's doors declares none (the test of the notice declares its own).
    monkeypatch.setattr(change_notice, "DECLARATION_PATH", tmp_path / "no-deck-changes.json")
    open_books.close_all()
    deck_wake.forget_all()
    tab_waking.forget_all()
    app = FastAPI()
    app.include_router(deck_routes.router)
    app.include_router(deck_operator_routes.router)
    app.include_router(deck_operator_calendar_routes.router)
    app.include_router(deck_peer_routes.router)
    # `with`: the loop of a client lives as long as the test, so the sends the doors start in the background can finish
    with TestClient(app) as client, TestClient(app, client=TAILNET_CLIENT) as screen, TestClient(app, client=PUBLIC_CLIENT) as public:
        yield SimpleNamespace(root=tmp_path, guard=guard, client=client, screen=screen, public=public, typed=typed, fail=fail,
                              tabs=isolated_state.sessions_meta)
    open_books.close_all()
    deck_wake.forget_all()
    tab_waking.forget_all()
    config_mod.get_config.cache_clear()


def made_before_the_rule(env, title: str, *fields: str, book: str = "personal") -> None:
    """Empty `fields` of the row titled `title`, as a row made before they were asked for holds them (the doors refuse a tab that puts such a
    row forward now): a test of what a decision does with a row that lacks one makes the row whole and then empties it here."""
    with sqlite3.connect(env.root / "state" / f"{book}.sqlite") as connection:
        for field in fields:
            connection.execute(f"UPDATE items SET {field} = NULL WHERE title = ?", (title,))


def made_unreadable(env, title: str, *, book: str = "personal") -> None:
    """Write a due day that is no day into the row titled `title`: a test of a refusal the operator's own press gets too (a field left empty does not stop them)."""
    with sqlite3.connect(env.root / "state" / f"{book}.sqlite") as connection:
        connection.execute("UPDATE items SET due = 'soon' WHERE title = ?", (title,))


def add_child_tab(env, tab_id: str = "ses_child", parent: str | None = "ses_deck") -> str:
    """A child tab of `parent` (`ses_deck`), run as the agent that child tabs run as, in the parent's tier. → its id."""
    env.tabs[tab_id] = SessionDef(id=tab_id, agent_id=CHILD_AGENT, title=tab_id, created_at=0, parent_id=parent, child=True, tier=DECK_TIER)
    return tab_id


def holding_project(env, tab: str = "ses_deck", book: str = "personal") -> int:
    """A project that holds the tasks of a test (a task is made only under a project): made once per test and book, with a goal of
    its own above it. → the project's id."""
    held = env.__dict__.setdefault("_holding_projects", {})
    if book not in held:
        goal = env.screen.post("/deck/operator/items", json={"book": book, "fields": {
            "level": "goal", "title": "Holding goal", "deadline": "2099-12-31", "deadline_with": "the operator", "due": "2099-12-28",
            "done_condition": "shipped"}}).json()["item"]["id"]
        held[book] = env.client.post("/deck/items", json={"tab": tab, "book": book, "operator_said": True, "fields": {
            "level": "project", "for_whom": "the team", "origin": "https://example.test/talk", "parent_id": goal, "title": "Holding project", "owner": "me", "deliverable": "a repo",
            "done_condition": "merged", "purpose": "to hold tasks", "start_planned": "2099-01-01", "due": "2099-12-27"}}).json()["item"]["id"]
    return held[book]


def made_in_the_old_form(env, item_id: int, recommendation: str | None, candidates: list[str] | None, *, book: str = "personal") -> None:
    """Give the operator's task `item_id` the recommendation and candidates a request for the operator held before the move: the doors refuse a new one
    that carries them, so a test of the old form puts them into the question of the row, in the table `questions`, as a moved book holds them."""
    with sqlite3.connect(env.root / ("firm" if book == "company" else "state") / f"{book}.sqlite") as connection:
        connection.execute("DELETE FROM questions WHERE item_id = ?", (item_id,))
        connection.execute("INSERT INTO questions (item_id, title, recommendation, candidates, asked_at) SELECT id, title, ?, ?, updated_at FROM items WHERE id = ?",
                           (recommendation, json.dumps(candidates or []), item_id))


def ask_decision(env, fields: dict, *, tab: str = "ses_deck", book: str = "personal", project: int | None = None):
    """A question the tab puts to the operator on a task it makes for it, under `project` (the holding project when none is named). `fields` holds the words
    of the question: its `title` (the title of the task and the question), `recommendation`, `candidates`, `due`, and as wanted `needs_human`,
    `conclusion` and `done_condition`. → the refusal of the door, else the task as the door reads it."""
    made = env.client.post("/deck/items", json={"tab": tab, "book": book, "fields": {**ESTIMATES, 
        "level": "task", "no_depends": True, "parent_id": project or holding_project(env, tab, book), "title": fields["title"], "assignee": "me",
        "done_condition": fields.get("done_condition", "decided"), "start_planned": "2099-12-01", "due": "2099-12-19"}})
    if made.status_code != 200:
        return made
    row = made.json()["item"]["id"]
    words = {**asked_form(fields["candidates"]), **{name: fields[name] for name in ("conclusion", "needs_human") if name in fields}}
    asked = env.client.post(f"/deck/items/{book}/{row}/ask", json={
        "tab": tab, "question": fields["title"], "recommendation": fields["recommendation"], "candidates": fields["candidates"],
        "due": fields["due"], **words})
    return env.client.get(f"/deck/items/{book}/{row}", params={"tab": tab}) if asked.status_code == 200 else asked


def make_tree(env) -> dict[str, int]:
    """A goal (made by the operator), a project of the Deck tier and a task of it (with the estimates and the actuals a task is
    taken up and done with), through the doors. → their ids."""
    goal = env.screen.post("/deck/operator/items", json={"book": "personal", "fields": {
        "level": "goal", "title": "Goal", "deadline": "2099-12-31", "deadline_with": "the operator", "due": "2099-12-28", "done_condition": "shipped"}})
    goal_id = goal.json()["item"]["id"]
    project = env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "operator_said": True, "fields": {
        "level": "project", "for_whom": "the team", "origin": "https://example.test/talk", "parent_id": goal_id, "title": "Project", "owner": "me", "deliverable": "a repo",
        "done_condition": "merged", "purpose": "to ship", "start_planned": "2099-12-01", "due": "2099-12-25"}}).json()["item"]["id"]
    task = env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "fields": {
        "level": "task", "no_depends": True, "parent_id": project, "title": "Task", "assignee": "me", "done_condition": "it works",
        "start_planned": "2099-12-01", "due": "2099-12-20", **ESTIMATES, **ACTUALS}}).json()["item"]["id"]
    return {"goal": goal_id, "project": project, "task": task}


def wait_for(condition, seconds: float = 20.0) -> bool:
    """Wait for a background send to finish: True as soon as `condition()` holds, False when it did not within `seconds` (long, since
    a busy machine takes seconds over a send; a test that nothing comes gives its own short time)."""
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return bool(condition())


def age_last_tries(ago: timedelta = timedelta(hours=2)) -> None:
    """Move the last counted try of every owed notice `ago` into the past, so that the patrol meets a refused one that long after it."""
    when = (datetime.now(timezone.utc) - ago).isoformat(timespec="seconds")
    for declaration in read_declarations().books:
        if declaration.database_file.is_file():
            with open_books.database_of(declaration).transaction() as connection:
                connection.execute("UPDATE pending_notices SET last_attempt_at = ? WHERE delivered_at IS NULL AND gave_up_at IS NULL", (when,))


def record_commands(env, monkeypatch, *rows: tuple[str, str]) -> Path:
    """The record of every tab's conversation holds, for each `(time, command)`, the two rows Claude Code writes for a command the operator ran with `!`
    (what was typed and what it printed, which repeats the command here). → the record's file."""
    path = env.root / "record.jsonl"
    written = [{"type": "user", "isSidechain": False, "rowSource": "local", "userType": "external", "timestamp": at, "message": {"role": "user", "content": content}}
               for at, command in rows for content in (f"<bash-input>{command}</bash-input>", f"<bash-stdout>{command}</bash-stdout><bash-stderr></bash-stderr>")]
    path.write_text("".join(json.dumps(row) + "\n" for row in written), encoding="utf-8")
    monkeypatch.setattr(operator_words, "jsonl_path_for_session", lambda tab_id: path)
    return path


def make_do(env, project: int, title: str = "Make the key again") -> int:
    """A task the operator does with their own hands, made by the tab `ses_deck` under `project`. → its id."""
    made = env.client.post("/deck/items", json={"tab": "ses_deck", "book": "personal", "fields": {
        "level": "task", "no_depends": True, "parent_id": project, "title": title, "assignee": "operator", "done_condition": "the new key works",
        "due": "2099-12-10", **DO_STORY}})
    return made.json()["item"]["id"]


def files_holding(root: Path, text: str, *, but: Path) -> list[str]:
    """The files under `root` that hold `text`, the file `but` left out."""
    return [str(path) for path in sorted(root.rglob("*")) if path.is_file() and path != but and text.encode() in path.read_bytes()]
