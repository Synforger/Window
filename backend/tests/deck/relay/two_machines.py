"""Two machines in one process, for the tests of a book kept on the other machine: `company` declares `personal peer:home <place> -` (and its own `company` book), `home` keeps the
`personal` book in a file. The app is the same for both: a call from one to the other (`peers/peer_call.py`, replaced here) switches the configuration to the machine it goes to,
runs the call from the sender's address, and switches back, so each machine reads its own declarations and writes its own file. `machines` starts as the company
(`deck_env`'s clients are the company's tabs and screen); `machines.machines.use("home")` makes the same clients the home machine's. The two share their tabs and their
data folder until a test gives each its own (`split`). What was typed into a tab, and on which machine, is `delivered`. The words of the sheet are typed after the door has answered: they
wait in `pending`, each with the machine whose backend would type them, until `flush` runs them as that machine.
"""
from __future__ import annotations

import time
import urllib.error
from types import SimpleNamespace
from typing import Coroutine

import pytest
from starlette.testclient import TestClient

from backend._common import paths
from backend._common.state import SessionDef
from backend.deck.doors import notice_sender, tab_opener, talk_delivery, talk_outbox, tier_folders, tier_holder, tier_sight
from backend.peers import peer_call, peer_health, peer_health_store
from backend.tests.deck.deck_env import AGENT, TABS, deck_env, wait_for  # noqa: F401
from backend.routes import agent_messages

URLS = {"company": "http://company.test:8766", "home": "http://home.test:8766"}
ADDRESSES = {"company": "203.0.113.9", "home": "203.0.113.10"}
OTHER = {"company": "home", "home": "company"}


class Machines:
    """Which machine this process is now, the calls between them (`calls`: `(sender, method, path)`), the machines that do not answer (`down`) and the ones whose version has no door (`old`).
    A machine in `slow` takes a call and gives no answer within the limit of the call, one in `failing` answers that status with no body, and one in `cutting` drops the connection
    at once; `waits` is the limit of every call."""

    def __init__(self, env, monkeypatch) -> None:
        self.env = env
        self.monkeypatch = monkeypatch
        #: The folder of the agent on each machine, with the folders of the tiers of `TABS` in it (the folders the tabs of a machine hold).
        self.agent_folders = {name: env.root / f"agent-{name}" for name in URLS}
        for folder in self.agent_folders.values():
            for _title, tier in TABS.values():
                (folder / tier).mkdir(parents=True)
        self.now = "company"
        self.calls: list[tuple[str, str, str]] = []
        self.down: set[str] = set()
        self.old: set[str] = set()
        self.slow: set[str] = set()
        self.failing: dict[str, int] = {}
        self.cutting: set[str] = set()
        self.waits: list[tuple[str, float]] = []
        self.last_seen: dict[str, dict] = {}
        self.peer_options: dict[str, dict] = {"company": {}, "home": {}}
        #: The tabs of each machine once they are apart (`split`), and `(machine, tab, text)` of everything typed.
        self.tabs: dict[str, dict[str, SessionDef]] | None = None
        self.delivered: list[tuple[str, str, str]] = []
        self.pending: list[tuple[str, Coroutine]] = []
        declared = {"company": {"personal": f"personal peer:home {env.root / 'state'} -\n", "company": f"company {env.root / 'firm' / 'company.sqlite'} {env.root / 'firm'} company\n"},
                    "home": {"personal": f"personal {env.root / 'home' / 'personal.sqlite'} {env.root / 'home'} -\n"}}
        for name, books in declared.items():
            folder = env.root / f"books-{name}"
            folder.mkdir()
            for book, line in books.items():
                (folder / f"{book}.txt").write_text(line)
        self.use("company")

    def split(self, *, company: dict[str, str], home: dict[str, str]) -> None:
        """Give each machine its own tabs (`{tab id: tier}`, each tab named by its id) and its own data folder."""
        self.tabs = {name: {tab: SessionDef(id=tab, agent_id=AGENT, title=tab, created_at=0, tier=tier) for tab, tier in found.items()}
                     for name, found in (("company", company), ("home", home))}
        self._take_tabs(self.now)

    def _take_tabs(self, name: str) -> None:
        self.env.tabs.clear()
        self.env.tabs.update(self.tabs[name])
        self.monkeypatch.setattr(paths, "DATA_DIR", self.env.root / f"data-{name}")

    def use(self, name: str) -> None:
        """Make this process `name`, once the notices a door left in the background are sent: one still on its way would switch the process while the test goes on."""
        assert wait_for(lambda: all(task.get_loop().is_closed() for task in list(notice_sender._tasks))), "a notice is still being sent"
        self.become(name)

    def become(self, name: str) -> None:
        """Take the name of `name`, its declarations and the other machine it knows. A call between the machines uses it (the notice being sent is waiting for that call), and a test that
        switches more with the machine puts its own in the place of this."""
        other = OTHER[name]
        if self.tabs is not None and name != self.now:
            self.tabs[self.now] = dict(self.env.tabs)
            self._take_tabs(name)
        self.now = name
        agents = {AGENT: {"cwd": str(self.agent_folders[name])}}
        self.monkeypatch.setattr(tier_folders, "tier_agents", lambda: agents)
        self.monkeypatch.setattr(tier_holder, "tier_agents", lambda: agents)
        self.monkeypatch.setattr(tier_sight, "agent_folder_of", tier_folders.agent_folder_of)
        self.env.guard.configure(machine_name=name, deck_books_dir=str(self.env.root / f"books-{name}"),
                                 agent_message_peers={other: {"url": URLS[other], "address": ADDRESSES[other], **self.peer_options[name]}})

    def trust_nothing_from(self, name: str) -> None:
        """`name` is not trusted with the operator's word by the other machine (`operator_said: false` in its entry)."""
        self.peer_options[OTHER[name]] = {"operator_said": False}
        self.use(self.now)

    def call(self, url: str, payload: dict | None, timeout: float) -> tuple[int, dict]:
        target = "home" if url.startswith(URLS["home"]) else "company"
        path = url.removeprefix(URLS[target])
        sender = self.now
        self.calls.append((sender, "POST" if payload is not None else "GET", path))
        self.waits.append(("POST" if payload is not None else "GET", timeout))
        if target in self.down:
            raise urllib.error.URLError("refused")
        if target in self.slow:
            time.sleep(timeout)
            raise TimeoutError("timed out")
        if target in self.cutting:
            raise ConnectionResetError("reset by peer")
        if target in self.failing:
            return self.failing[target], {}
        if target in self.old and path.startswith("/agent-messages/deck/relay"):
            return 404, {"detail": "Not Found"}
        self.become(target)
        try:
            other = TestClient(self.env.client.app, client=(ADDRESSES[sender], 50000))
            answer = other.post(path, json=payload) if payload is not None else other.get(path)
        finally:
            self.become(sender)
        return answer.status_code, answer.json() if answer.content else {}

    def flush(self) -> None:
        """Run the deliveries the doors left, each as the machine that left it."""
        while self.pending:
            machine, work = self.pending.pop(0)
            before = self.now
            self.use(machine)

            async def run() -> None:
                await work

            try:
                self.env.client.portal.call(run)
            finally:
                self.use(before)

    def forget_health(self) -> None:
        """Forget which machines did not answer, as the watch does when one is back."""
        for name in URLS:
            peer_health_store.update(name, lambda record: {})

    def calls_to(self, path: str) -> list[tuple[str, str, str]]:
        return [call for call in self.calls if call[2].startswith(path)]


@pytest.fixture
def machines(deck_env, monkeypatch):
    """The company's tabs and screen (`deck_env.client`, `.screen`) with the `personal` book at `home`; the operator's last words a tab's write rests on are `go ahead`."""
    made = Machines(deck_env, monkeypatch)
    talk_outbox.forget_on_way()
    monkeypatch.setattr(talk_outbox, "_spawn", lambda work: made.pending.append((made.now, work)))
    monkeypatch.setattr(peer_call, "_call_peer", made.call)
    # The loop of a machine played here ends with the call to it, and waits for the threads of its own only: with the shared ones of the backend, a notice the
    # machine still sends would switch the process back to it after the caller has gone on.
    monkeypatch.setattr(peer_call, "_peer_threads", None)
    monkeypatch.setattr(peer_health, "tailnet_peers", SimpleNamespace(peer_status=lambda address: made.last_seen.get(address, {"online": None, "last_seen": None})))
    woken: list[str] = []

    async def wake(tab_id: str) -> bool:
        woken.append(tab_id)
        return False

    monkeypatch.setattr(agent_messages, "_wake", wake)
    monkeypatch.setattr(tab_opener, "tab_needs_wake", lambda tab_id: True)
    made.woken = woken
    async def typing(tab_id: str, text: str) -> dict:
        answer = await notice_sender.deliver_or_keep(tab_id, text)
        made.delivered.append((made.now, tab_id, text))
        return answer

    monkeypatch.setattr(talk_delivery, "deliver_or_keep", typing)
    monkeypatch.setattr("backend.deck.relay.said_words.operator_words_of", lambda tab_id: "go ahead")
    monkeypatch.setattr("backend.deck.relay.said_words.operator_quote_is_said", lambda tab_id, quote: quote.strip() == "put it in")
    deck_env.machines = made
    return deck_env
