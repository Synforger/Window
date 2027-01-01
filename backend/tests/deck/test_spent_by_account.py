"""What a row used, by account: counted from the records under each account's folder when the row is done, each answer for
the one account it was paid by and on its day in Japan, written by hand as assumed parts, and kept where it is when the
table of accounts by tier moves the row's tier to another account."""
from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import backend._common.config as config_mod
from backend.deck.doors import actual_fill, actual_peer, book_reader, outlook
from backend.deck.doors.yardstick import Yardstick
from backend.deck.rules.actual_counted import ActualCounted
from backend.deck.service import item_service, read_service
from backend.deck.store.deck_database import MEMORY_PATH, DeckDatabase
from backend.deck.vocabulary import State
from backend.jsonl import head_records, tab_records
from backend.tests.deck.builders import ESTIMATES, HUMAN, build_tree, estimated, tab, task

T0 = datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc)  # 18:00 of the 13th in Japan
PRICES = '[models.model-x]\ninput = 2.0\noutput = 10.0\ncache_read = 0.1\n'
DOLLAR = 100_000  # output tokens that cost 1 dollar at model-x
ALPHA = tab("alpha", "tab-alpha")
WEIGHTS = {"personal": 2.0, "work": 1.0}


def iso(minutes: int) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat()


class Machine:
    """A machine with two accounts, each with its own records folder, in a folder of the test."""

    def __init__(self, folder: Path, monkeypatch) -> None:
        self.folder = folder
        self._monkeypatch = monkeypatch
        (folder / "prices.toml").write_text(PRICES)
        self.weigh(WEIGHTS)

    def weigh(self, weights: dict[str, float]) -> None:
        (self.folder / "yardstick.json").write_text(json.dumps({f"{account}:x": value for account, value in weights.items()}))

    def run_on(self, account: str) -> None:
        """Give every tier the account `account`."""
        config = {"accounts": {name: {"env": {"CLAUDE_CONFIG_DIR": str(self.folder / name)}} for name in WEIGHTS},
                  "model_prices": str(self.folder / "prices.toml"), "usage_yardstick": str(self.folder / "yardstick.json"),
                  "tier_accounts": {"default": {"parent": account, "child": account}}, "machine_name": "office",
                  "rate_limits_log": str(self.folder / "rate-limits.jsonl")}
        path = self.folder / "config.json"
        path.write_text(json.dumps(config))
        self._monkeypatch.setattr(config_mod, "CONFIG_PATH", path)
        config_mod.get_config.cache_clear()

    def share_records(self) -> None:
        """Make the records folder of `work` a link to that of `personal`."""
        (self.folder / "personal" / "projects").mkdir(parents=True)
        (self.folder / "work").mkdir()
        (self.folder / "work" / "projects").symlink_to(self.folder / "personal" / "projects")

    def log(self, *rows: tuple[str, str, int]) -> None:
        """The usage-window log: one (session, account, minute) for each row."""
        (self.folder / "rate-limits.jsonl").write_text("".join(
            json.dumps({"session_id": session, "account_id": account,
                        "timestamp": int((T0 + timedelta(minutes=minute)).timestamp())}) + "\n"
            for session, account, minute in rows))

    def record(self, account: str, session: str, answers: list[tuple[int, int]], *, producer: str | None = None,
               noted_for: str | None = "tab-alpha") -> None:
        """A record of `account` with an answer of `tokens` output tokens at each `(minute, tokens)`, made by `producer`."""
        producer = producer or session
        lines = [{"type": "assistant", "timestamp": iso(minute), "session_id": producer,
                  "message": {"id": f"{producer}-{minute}", "model": "model-x", "usage": {"output_tokens": tokens}}}
                 for minute, tokens in answers]
        path = self.folder / account / "projects" / "-work" / f"{session}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(line) + "\n" for line in lines))
        written = (T0 + timedelta(days=1)).timestamp()
        os.utime(path, (written, written))
        if noted_for is not None:
            tab_records.add(noted_for, path)


@pytest.fixture
def machine(tmp_path, monkeypatch):
    # The default records folder is read too, so it must not be the real one of whoever runs the tests
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(head_records, "history", SimpleNamespace(ended=lambda tab_id: []))
    monkeypatch.setattr(head_records, "jsonl_watcher", SimpleNamespace(get_jsonl_for=lambda tab_id: None))
    monkeypatch.setattr(tab_records, "TAB_RECORDS_PATH", tmp_path / "tab_records.jsonl")
    made = Machine(tmp_path, monkeypatch)
    made.run_on("personal")
    yield made
    monkeypatch.undo()
    config_mod.get_config.cache_clear()


@pytest.fixture
def book(machine):
    with DeckDatabase.open(MEMORY_PATH, scale_source=Yardstick.read) as opened:
        yield opened


def started(database: DeckDatabase, **changes) -> int:
    ids = build_tree(database)
    values = {**ESTIMATES, "due": "2026-12-16", **changes}
    row = item_service.create_item(database, ALPHA, estimated(task(parent_id=ids["project"], title="work", **values))).id
    item_service.start_item(database, ALPHA, row, "sess-a", at=iso(0))
    return row


def done(database: DeckDatabase, row: int):
    return actual_fill.done_with_fill(database, ALPHA, row, evidence="commit abc https://example.test/proof", at=iso(50)).item


def parts(database: DeckDatabase, row: int) -> list[tuple]:
    found = [(part.side, part.account, part.day, part.pct, part.hours, part.assumed)
             for part in read_service.spent_parts_of_all(database).get(row, [])]
    return sorted(found, key=repr)


def account_use(database: DeckDatabase, row: int) -> dict:
    return next(found["account_use"] for found in book_reader.read_rows(database, "personal") if found["id"] == row)


def windows(monkeypatch) -> None:
    end = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(outlook, "read_all_rate_limits_tail",
                        lambda: [{"account_id": account, "seven_day_pct": 10, "seven_day_resets_at": end} for account in WEIGHTS])


def test_a_row_worked_on_two_accounts_splits_in_two_and_weighed_back_is_what_the_count_gives(machine, book) -> None:
    row = started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    machine.record("work", "sess-b", [(15, DOLLAR), (25, DOLLAR)])
    item = done(book, row)
    assert item.actual_head_pct == 1.5  # 3 dollars over the 2 of the table's account, as before
    found = read_service.spent_parts_of_all(book)[row]
    spent = {part.account: part.pct for part in found if part.side == "head" and part.pct is not None}
    assert spent == {"personal": 0.5, "work": 2.0}
    assert sum(part.pct * part.cost_per_pct for part in found if part.side == "head" and part.pct) == item.actual_head_pct * WEIGHTS["personal"]
    assert {part.account: round(part.hours * 60) for part in found if part.hours is not None} == {"personal": 5, "work": 20}
    assert {part.day for part in found} == {"2026-12-13"} and {part.machine for part in found} == {"office"}
    assert not any(part.assumed for part in found)


def head_pcts(database: DeckDatabase, row: int) -> dict:
    return {part[1]: part[3] for part in parts(database, row) if part[0] == "head" and part[3] is not None}


def test_in_a_shared_folder_what_one_account_used_is_not_the_tables(machine, book) -> None:
    machine.share_records()
    row = started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    machine.log(("sess-a", "work", 5))
    done(book, row)
    assert head_pcts(book, row) == {"work": 1.0}


def test_a_conversation_moved_on_the_way_splits_the_row_by_when_each_answer_was_given(machine, book) -> None:
    machine.share_records()
    row = started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR), (15, DOLLAR)])
    machine.log(("sess-a", "personal", 5), ("sess-a", "work", 15))
    done(book, row)
    assert head_pcts(book, row) == {"personal": 0.5, "work": 1.0}
    assert {part.account: round(part.hours * 60) for part in read_service.spent_parts_of_all(book)[row]
            if part.hours is not None} == {"personal": 5, "work": 10}


def test_what_no_account_is_told_for_is_a_part_of_no_account(machine, book) -> None:
    machine.share_records()
    row = started(book, estimate_head_pct=5.0, estimate_children_pct=0.0, estimate_hours=1.0)
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    done(book, row)
    assert head_pcts(book, row) == {None: 0.5}  # written in the table's window, as no window is told
    assert [part[5] for part in parts(book, row) if part[0] == "head"] == [False, False]
    assert [(entry["account"], entry["pct"]) for entry in account_use(book, row)["spent"] if entry["side"] == "head"] == [(None, 0.5)]


def test_the_table_moving_to_another_account_leaves_what_was_used_and_turns_what_is_left(machine, book, monkeypatch) -> None:
    row = started(book, estimate_head_pct=5.0, estimate_children_pct=0.0, estimate_hours=1.0)
    machine.record("personal", "sess-a", [(5, DOLLAR), (15, DOLLAR)])
    done(book, row)
    item_service.move_state(book, HUMAN, row, State.DOING)
    assert account_use(book, row)["left"][0] == {"side": "head", "account": "personal", "pct": 4.0}
    machine.run_on("work")
    found = account_use(book, row)
    assert [entry for entry in found["spent"] if entry["side"] == "head"] == [{"side": "head", "account": "personal", "pct": 1.0, "assumed": False}]
    assert found["estimate"][0] == {"side": "head", "account": "work", "pct": 10.0}
    assert found["left"][0] == {"side": "head", "account": "work", "pct": 8.0}
    windows(monkeypatch)
    entries = {entry["account"]: entry for entry in outlook.read_outlook([("personal", book)], date(2026, 12, 14))["accounts"]}
    assert entries["personal"]["actual"]["head_pct"] == 1.0 and entries["personal"]["planned"]["pct"] == 0.0
    assert entries["work"]["actual"]["pct"] == 0.0 and entries["work"]["planned_open"]["head_pct"] == 8.0


def test_a_copy_a_move_of_account_leaves_is_counted_once_for_the_account_that_made_it(machine, book) -> None:
    row = started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    machine.record("work", "sess-b", [(5, DOLLAR)], producer="sess-a")
    machine.record("work", "sess-b2", [(15, DOLLAR)])
    done(book, row)
    assert [(part[1], part[3]) for part in parts(book, row) if part[0] == "head" and part[3] is not None] == [("personal", 0.5), ("work", 1.0)]


def test_the_original_of_a_copy_is_found_by_its_name_though_the_tab_was_never_noted_with_it(machine, book) -> None:
    row = started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR)], noted_for=None)
    machine.record("work", "sess-b", [(5, DOLLAR)], producer="sess-a")
    done(book, row)
    assert [(part[1], part[3]) for part in parts(book, row) if part[0] == "head" and part[3] is not None] == [("personal", 0.5)]


def test_a_side_with_an_account_that_cannot_be_weighed_is_assumed_on_the_account_of_the_table(machine, book) -> None:
    row = started(book)
    machine.record("personal", "sess-a", [(5, DOLLAR)])
    machine.record("work", "sess-b", [(15, DOLLAR)])
    machine.weigh({"personal": 2.0})
    done(book, row)
    assert [(part[1], part[3], part[5]) for part in parts(book, row) if part[0] == "head" and part[3] is not None] == [("personal", 1.0, True)]


def test_an_actual_written_by_hand_is_assumed_on_the_account_of_the_table_and_dated_by_the_done(machine, book) -> None:
    row = started(book)
    item_service.record_actual(book, ALPHA, row, head_pct=1.0, children_pct=2.0, hours=3.0, at=iso(-2000))
    assert {part[2] for part in parts(book, row)} == {"2026-12-12"}
    done(book, row)
    assert parts(book, row) == [("children", "personal", "2026-12-13", 2.0, None, True),
                                ("head", "personal", "2026-12-13", 1.0, None, True),
                                ("head", "personal", "2026-12-13", None, 3.0, True)]
    machine.run_on("work")
    item_service.update_item(book, HUMAN, row, {"actual_head_pct": 4.0}, at=iso(100))
    assert ("head", "work", "2026-12-13", 4.0, None, True) in parts(book, row)
    assert ("children", "personal", "2026-12-13", 2.0, None, True) in parts(book, row)


def test_an_estimate_is_kept_with_the_account_it_was_written_for_up_to_the_rows_above(machine, book) -> None:
    row = started(book, estimate_head_pct=1.0)
    machine.run_on("work")
    assert account_use(book, row)["estimate"][0] == {"side": "head", "account": "work", "pct": 2.0}
    item_service.update_item(book, ALPHA, row, {"estimate_head_pct": 3.0})
    assert account_use(book, row)["estimate"][0] == {"side": "head", "account": "work", "pct": 3.0}
    # the other task of the project was written for `personal`: its 1 is 2 of `work`, beside the 3 written for `work`
    project_id = read_service.get_item(book, row).parent_id
    assert account_use(book, project_id)["estimate"][0] == {"side": "head", "account": "work", "pct": 5.0}


def test_a_machine_that_tells_no_parts_is_stood_in_by_assumed_ones_of_its_values(machine, book, monkeypatch) -> None:
    ids = build_tree(book)
    row = item_service.create_item(book, ALPHA, task(parent_id=ids["project"], title="there", **ESTIMATES)).id
    item_service.start_item(book, tab("alpha", "home:tab-far"), row, "sess-far", at=iso(0))
    answer = ActualCounted({"actual_head_pct": 1.0, "actual_children_pct": 0.5, "actual_hours": 2.0}, parts=None)
    monkeypatch.setattr(actual_peer, "ask", lambda machine_name, spans, holder: replace(answer))
    done(book, row)
    assert [(part.side, part.machine, part.pct, part.hours, part.assumed) for part in read_service.spent_parts_of_all(book)[row]] == [
        ("head", "home", 1.0, None, True), ("children", "home", 0.5, None, True), ("head", "home", None, 2.0, True)]


def test_the_parts_cross_between_the_machines_and_a_reply_without_them_is_read_as_none() -> None:
    body = ActualCounted({"actual_head_pct": 1.0, "actual_children_pct": 0.0, "actual_hours": 0.0}).as_json()
    assert ActualCounted.from_json(body).parts == []
    assert ActualCounted.from_json({name: value for name, value in body.items() if name != "parts"}).parts is None
    assert ActualCounted.from_json({**body, "parts": [{"side": "elsewhere"}]}) is None
