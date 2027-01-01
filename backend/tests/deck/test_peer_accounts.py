"""Two machines: the book is kept on the one whose table gives the tier `personal`, the other machine's table gives it
`work`. What a tab of the other machine writes is stamped by that machine's table as last received, what was stamped before
it had been received is stamped again once, a change of that table leaves what was used and turns what is left, and the
door gives accounts by the mark of a tier alone."""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

import backend._common.config as config_mod
from backend.accounts.tier_account_settings import tier_mark
from backend.deck.doors import account_tables, book_reader, outlook, peer_accounts
from backend.deck.doors.yardstick import Yardstick
from backend.deck.rules.peer_table import PeerTable
from backend.deck.rules.spent_part import SpentPart
from backend.deck.service import item_service, read_service, spent_service
from backend.deck.store import peer_account_tables, spent_part_rows
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.deck.store.migration_list import MIGRATIONS
from backend.peers.peer_call import PeerReply
from backend.routes import deck_peer
from backend.tests.deck.builders import HUMAN, build_tree, tab, task

TIER = "agent_a:tiers/AP"
PEER_ADDRESS = "100.64.0.2"
FAR = tab(TIER, "company:ses_far")
NEAR = tab(TIER, "ses_near")
WEIGHTS = {"personal": 56.0, "work": 24.0}
RESET = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc).timestamp()


def table_of_company(account: str = "work", received_at: str = "2026-12-13T00:00:00+00:00") -> PeerTable:
    return PeerTable(received_at, ("personal", "personal"), {tier_mark("tiers/AP"): (account, account)}, WEIGHTS, {"work": RESET})


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    """The machine that keeps the book: `personal` for every tier, one other machine called `company`."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "yardstick.json").write_text(json.dumps({"personal:x": WEIGHTS["personal"]}))
    config = {"accounts": {"personal": {}}, "usage_yardstick": str(tmp_path / "yardstick.json"), "machine_name": "home",
              "tier_accounts": {"default": {"parent": "personal", "child": "personal"}},
              "agent_message_peers": {"company": {"url": "https://company.test", "address": PEER_ADDRESS}}}
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    monkeypatch.setattr(config_mod, "CONFIG_PATH", path)
    config_mod.get_config.cache_clear()
    yield tmp_path
    monkeypatch.undo()
    config_mod.get_config.cache_clear()


@pytest.fixture
def book(home):
    with DeckDatabase.open(MEMORY_PATH, scale_source=Yardstick.read) as opened:
        yield opened


def row_of_ap(database: DeckDatabase, **values) -> int:
    ids = build_tree(database)
    return item_service.create_item(database, HUMAN, task(parent_id=ids["project"], title="there", assignee=TIER, **values)).id


def account_use(database: DeckDatabase, row: int) -> dict:
    return next(found["account_use"] for found in book_reader.read_rows(database, "personal") if found["id"] == row)


def received(monkeypatch, book: DeckDatabase, table: PeerTable) -> None:
    """The look of the timer: the other machine answers `table`, and the book is one this machine holds."""
    async def answer(name, peer, path, timeout):
        return PeerReply(200, {"ok": True, **table.as_json()}, connected=True)

    monkeypatch.setattr(peer_accounts, "call_peer", answer)
    declared = SimpleNamespace(books=[SimpleNamespace(database_file=Path(__file__), name="personal")])
    monkeypatch.setattr(peer_accounts, "read_declarations", lambda: declared)
    monkeypatch.setattr(peer_accounts, "database_of", lambda declaration: book)
    assert asyncio.run(peer_accounts.receive()) == 1


def test_a_tab_of_the_other_machine_writes_by_that_machines_table(home, book) -> None:
    peer_account_tables.keep("company", table_of_company())
    row = row_of_ap(book)
    item_service.update_item(book, FAR, row, {"estimate_head_pct": 0.5})
    assert account_use(book, row)["estimate"] == [{"side": "head", "account": "work", "pct": 0.5}]
    item_service.record_actual(book, FAR, row, head_pct=0.25)
    assert account_use(book, row)["spent"] == [{"side": "head", "account": "work", "pct": 0.25, "assumed": True}]
    assert account_use(book, row)["left"] == [{"side": "head", "account": "work", "pct": 0.25}]
    assert account_tables.accounts_read_at(book) == "2026-12-13T00:00:00+00:00"


def test_a_row_of_this_machine_alone_rests_on_no_other_table(home, book) -> None:
    peer_account_tables.keep("company", table_of_company())
    row = row_of_ap(book)
    item_service.update_item(book, NEAR, row, {"estimate_head_pct": 0.5})
    assert account_use(book, row)["estimate"] == [{"side": "head", "account": "personal", "pct": 0.5}]
    assert account_tables.accounts_read_at(book) is None


def test_the_operators_write_takes_the_table_of_the_tab_that_wrote_the_row_last(home, book) -> None:
    peer_account_tables.keep("company", table_of_company())
    row = row_of_ap(book)
    item_service.add_log_line(book, FAR, row, what="worked there")
    item_service.update_item(book, HUMAN, row, {"estimate_head_pct": 0.5})
    assert account_use(book, row)["estimate"] == [{"side": "head", "account": "work", "pct": 0.5}]


def test_what_is_written_before_the_table_arrives_is_stamped_again_once_with_the_percent_as_it_was(home, book, monkeypatch) -> None:
    row = row_of_ap(book)
    item_service.update_item(book, FAR, row, {"estimate_head_pct": 0.5})
    item_service.record_actual(book, FAR, row, head_pct=0.25)
    other = item_service.create_item(book, HUMAN, task(parent_id=read_service.get_item(book, row).parent_id, title="here",
                                                       assignee=TIER)).id
    item_service.update_item(book, NEAR, other, {"estimate_head_pct": 0.5})
    assert account_use(book, row)["estimate"] == [{"side": "head", "account": "personal", "pct": 0.5}]
    received(monkeypatch, book, table_of_company())
    assert account_use(book, row)["estimate"] == [{"side": "head", "account": "work", "pct": 0.5}]
    assert account_use(book, row)["spent"] == [{"side": "head", "account": "work", "pct": 0.25, "assumed": True}]
    assert read_service.get_item(book, row).estimate_head_pct == 0.5
    assert account_use(book, other)["estimate"] == [{"side": "head", "account": "personal", "pct": 0.5}]
    assert spent_service.settle_provisional(book, Yardstick.read()) == 0  # settled once


def test_the_stamps_of_the_migration_take_the_other_machines_table_and_then_turn_when_it_changes(home, monkeypatch) -> None:
    path = str(home / "deck.sqlite")
    before = next(step.version for step in MIGRATIONS if step.name == "account_use") - 1
    DeckDatabase.open(path, migrations_to_take=MIGRATIONS[:before]).close()
    connection = sqlite3.connect(path)
    now = "2026-12-01T00:00:00+00:00"
    connection.execute("INSERT INTO items (level, title, state, assignee, estimate_head_pct, created_at, updated_at) "
                       "VALUES ('task', 'row', 'doing', ?, 0.5, ?, ?)", (TIER, now, now))
    connection.execute("INSERT INTO events (item_id, at, writer_kind, writer_id, kind, payload) VALUES (1, ?, 'tab', "
                       "'company:ses_far', 'logged', '{\"what\": \"x\"}')", (now,))
    connection.commit()
    connection.close()
    with DeckDatabase.open(path, scale_source=Yardstick.read) as book:
        assert account_use(book, 1)["estimate"] == [{"side": "head", "account": "personal", "pct": 0.5}]
        received(monkeypatch, book, table_of_company())
        assert account_use(book, 1)["estimate"] == [{"side": "head", "account": "work", "pct": 0.5}]
        with book.transaction() as writing:
            spent_part_rows.replace(writing, 1, [SpentPart("head", "work", "company", "2026-12-13", pct=0.2,
                                                           cost_per_pct=WEIGHTS["work"])])
        received(monkeypatch, book, table_of_company("personal", "2026-12-14T00:00:00+00:00"))
        found = account_use(book, 1)
        assert found["estimate"] == [{"side": "head", "account": "personal", "pct": round(0.5 * 24.0 / 56.0, 6)}]
        assert found["spent"] == [{"side": "head", "account": "work", "pct": 0.2, "assumed": False}]
        (left,) = found["left"]
        assert left["account"] == "personal" and left["pct"] == pytest.approx(0.3 * 24.0 / 56.0, abs=2e-6)


def test_a_row_of_this_machines_own_tabs_is_settled_though_the_other_gives_no_table(home, book, monkeypatch) -> None:
    near, far = row_of_ap(book), None
    item_service.update_item(book, NEAR, near, {"estimate_head_pct": 0.5})
    far = item_service.create_item(book, HUMAN, task(parent_id=read_service.get_item(book, near).parent_id, title="far", assignee=TIER)).id
    item_service.update_item(book, FAR, far, {"estimate_head_pct": 0.5})
    with book.transaction() as writing:
        writing.execute("UPDATE items SET estimate_head_provisional = 1")

    async def asleep(name, peer, path, timeout):
        return PeerReply(None)

    monkeypatch.setattr(peer_accounts, "call_peer", asleep)
    declared = SimpleNamespace(books=[SimpleNamespace(database_file=Path(__file__), name="personal")])
    monkeypatch.setattr(peer_accounts, "read_declarations", lambda: declared)
    monkeypatch.setattr(peer_accounts, "database_of", lambda declaration: book)
    assert asyncio.run(peer_accounts.receive()) == 0
    stamps = read_service.estimate_stamps_of_all(book)
    assert (stamps[near]["head"].provisional, stamps[far]["head"].provisional) == (False, True)


def test_the_last_table_is_kept_while_the_other_machine_does_not_give_one(home, book, monkeypatch) -> None:
    peer_account_tables.keep("company", table_of_company())
    for reply in (PeerReply(None), PeerReply(404, {"detail": "Not Found"}), PeerReply(200, {"ok": True})):
        async def answer(name, peer, path, timeout, reply=reply):
            return reply

        monkeypatch.setattr(peer_accounts, "call_peer", answer)
        assert asyncio.run(peer_accounts.receive()) == 0
    assert peer_account_tables.read() == {"company": table_of_company()}


def test_an_account_this_machine_cannot_weigh_is_weighed_as_the_other_says_and_is_not_told_back_as_its_own(home) -> None:
    peer_account_tables.keep("company", table_of_company())
    assert Yardstick.read().weight_of("personal") == WEIGHTS["personal"]
    assert Yardstick.read().weight_of("work") == WEIGHTS["work"]
    assert "work" not in peer_accounts.given().weights


def test_the_outlook_shows_the_other_machines_account_by_its_reset_and_says_what_it_leaves_out(home, book, monkeypatch) -> None:
    table = table_of_company()
    peer_account_tables.keep("company", table)
    row = row_of_ap(book, due="2026-12-16")
    item_service.update_item(book, FAR, row, {"estimate_head_pct": 0.5})
    monkeypatch.setattr(outlook, "read_all_rate_limits_tail", lambda: [])
    entries = {entry["account"]: entry for entry in outlook.read_outlook([("personal", book)], date(2026, 12, 14))["accounts"]}
    assert entries["work"]["planned"]["head_pct"] == 0.5 and entries["work"]["unknown"] is False
    assert entries["work"]["window_end"].startswith("2026-12-19") and entries["personal"]["unknown"] is False
    peer_account_tables.keep("company", PeerTable(table.received_at, table.default, {tier_mark("tiers/AP"): ("other", "other")},
                                                  WEIGHTS, {"other": RESET}))
    entries = {entry["account"]: entry for entry in outlook.read_outlook([("personal", book)], date(2026, 12, 14))["accounts"]}
    assert entries["other"]["unknown"] is True and entries["other"]["planned"]["pct"] == 0.0 and entries["other"]["over"] is None


def test_the_door_gives_accounts_by_the_mark_of_a_tier_to_the_other_machine_alone(home, monkeypatch) -> None:
    path = home / "config.json"
    config = json.loads(path.read_text())
    config["tier_accounts"]["tiers"] = {tier_mark("tiers/AP"): {"label": "Secret label", "parent": "personal", "child": "personal"}}
    path.write_text(json.dumps(config))
    config_mod.get_config.cache_clear()
    app = FastAPI()
    app.include_router(deck_peer.router)
    assert TestClient(app).get(peer_accounts.PEER_ACCOUNTS_PATH).status_code == 403
    answer = TestClient(app, client=(PEER_ADDRESS, 50000)).get(peer_accounts.PEER_ACCOUNTS_PATH)
    body = answer.json()
    assert body["rows"] == {tier_mark("tiers/AP"): {"parent": "personal", "child": "personal"}}
    assert body["weights"] == {"personal": 56.0} and "Secret label" not in answer.text and "tiers/AP" not in answer.text
    assert PeerTable.from_json(body, "now") is not None
