"""What an account's conversations cost within a span (`usage/account_cost.py`): which answers are counted, and for
which account when records of two accounts hold one answer."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import pytest

import backend._common.config as config_mod
import backend.usage.account_cost as cost_mod
import backend.usage.answer_accounts as accounts_mod
from backend.tests.limit_samples import use_accounts
from backend.usage.account_cost import account_cost
from backend.usage.settled_accounts import SettledAccounts

SINCE = 1_796_000_000
UNTIL = SINCE + 1000
#: 1 USD for a million input tokens, so that a sum reads as the tokens counted
PRICES = {"cache_write": {}, "models": {"model-a": {"input": 1.0, "output": 1.0, "cache_read": 1.0},
                                        "model-b": {"input": 2.0, "output": 2.0, "cache_read": 2.0}}}
MILLION = 1_000_000


def _answer(identifier: str, at: float = SINCE + 1, model: str = "model-a", tokens: int = MILLION,
            by: str = "") -> dict:
    """An answer's row; `by` is the session that made it, which a copy of the row keeps."""
    stamp = datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")
    return {"type": "assistant", "timestamp": stamp, **({"session_id": by} if by else {}),
            "message": {"id": identifier, "model": model, "usage": {"input_tokens": tokens}}}


def _record(folder, name: str, rows: list, written_at: float = SINCE + 10):
    path = folder / "-Users-someone-work" / f"{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join((row if isinstance(row, str) else json.dumps(row)) + "\n" for row in rows), encoding="utf-8")
    os.utime(path, (written_at, written_at))
    return path


@pytest.fixture
def records(tmp_path, monkeypatch):
    """The records folder of the account `work`. `personal` is the default account, under a home of the test."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    use_accounts(monkeypatch, {"work": {"env": {"CLAUDE_CONFIG_DIR": str(tmp_path / "work")}}, "personal": {"env": {}}})
    config_mod.get_config()["rate_limits_log"] = str(tmp_path / "rate-limits.jsonl")
    folder = tmp_path / "work" / "projects"
    folder.mkdir(parents=True)
    (tmp_path / "home" / ".claude" / "projects").mkdir(parents=True)
    return folder


@pytest.fixture
def personal(records, tmp_path):
    """The records folder of the account `personal`."""
    return tmp_path / "home" / ".claude" / "projects"


def _limit_rows(tmp_path, *rows: tuple[str, str, float]) -> None:
    """The usage-window log: one (session, account, time) for each row."""
    (tmp_path / "rate-limits.jsonl").write_text("".join(
        json.dumps({"session_id": session, "account_id": account, "timestamp": int(at)}) + "\n"
        for session, account, at in rows), encoding="utf-8")


def _cost(account: str = "work"):
    return account_cost(account, SINCE, UNTIL, PRICES)


def _answers_by_account() -> tuple[int, int]:
    return _cost("work")["answers"], _cost("personal")["answers"]


def test_the_answers_of_every_record_are_summed_by_model(records):
    _record(records, "one", [_answer("a"), _answer("b", model="model-b")])
    _record(records, "two", [_answer("c")])
    assert _cost() == {"account": "work", "since": SINCE, "until": UNTIL, "usd": 4.0, "sessions": 2, "answers": 3,
                       "unpriced_tokens": 0, "usd_by_model": {"model-a": 2.0, "model-b": 2.0}, "shared_with": [],
                       "substituted_models": {}, "unattributed_usd": 0.0, "unattributed_answers": 0}


def test_an_answer_written_twice_in_one_record_counts_once(records):
    _record(records, "one", [_answer("a"), _answer("a")])
    assert (_cost()["usd"], _cost()["answers"]) == (1.0, 1)


def test_a_conversation_two_accounts_hold_adds_up_to_one_between_them(records, personal):
    conversation = [_answer("a", by="first"), _answer("b", model="model-b", by="first")]
    _record(records, "first", conversation)
    _record(personal, "moved", conversation)
    work, own = _cost("work"), _cost("personal")
    assert (work["usd"] + own["usd"], work["answers"] + own["answers"]) == (3.0, 2)


@pytest.mark.parametrize("seconds_off, answers", [(60, (0, 1)), (-60, (0, 1)), (61, (1, 0))])
def test_a_shared_answer_goes_to_the_account_the_usage_log_has_the_conversation_on_then(
        records, personal, tmp_path, seconds_off, answers):
    """Work holds the original; the log has the conversation on `personal` within a minute of the answer, or not."""
    _record(records, "first", [_answer("a", SINCE + 100, by="first")])
    _record(personal, "moved", [_answer("a", SINCE + 100, by="first")])
    _limit_rows(tmp_path, ("moved", "personal", SINCE + 100 + seconds_off), ("stranger", "work", SINCE + 100))
    assert _answers_by_account() == answers


def test_the_nearest_row_of_the_usage_log_decides(records, personal, tmp_path):
    _record(records, "first", [_answer("a", SINCE + 100, by="first")])
    _record(personal, "moved", [_answer("a", SINCE + 100, by="first")])
    _limit_rows(tmp_path, ("first", "personal", SINCE + 70), ("moved", "work", SINCE + 110))
    assert _answers_by_account() == (1, 0)


@pytest.mark.parametrize("producer, answers", [("later", (1, 0)), ("gone", (0, 1))])
def test_without_a_row_a_shared_answer_stays_with_the_record_of_its_session_or_else_the_one_made_first(
        records, personal, producer, answers):
    _record(records, "later", [_answer("a", by=producer)], written_at=SINCE + 20)
    _record(personal, "earlier", [_answer("a", by=producer)], written_at=SINCE + 10)
    assert _answers_by_account() == answers


def test_a_record_that_holds_only_copies_is_no_session(records):
    _record(records, "first", [_answer("a", by="first")])
    _record(records, "copy", [_answer("a", by="first")])
    _record(records, "carried-on", [_answer("a", by="first"), _answer("b", by="carried-on")])
    assert (_cost()["usd"], _cost()["answers"], _cost()["sessions"]) == (2.0, 2, 2)


def test_the_span_takes_its_start_and_leaves_its_end(records):
    _record(records, "one", [_answer("before", SINCE - 1), _answer("start", SINCE), _answer("last", UNTIL - 1),
                             _answer("end", UNTIL)])
    assert (_cost()["usd"], _cost()["answers"]) == (2.0, 2)


def test_a_record_not_written_since_the_start_is_not_read(records):
    _record(records, "old", [_answer("a")], written_at=SINCE - 1)
    assert (_cost()["usd"], _cost()["sessions"]) == (0.0, 0)


def test_the_tokens_of_a_model_without_a_price_are_counted_apart(records):
    _record(records, "one", [_answer("a"), _answer("b", model="model-new", tokens=700)])
    assert (_cost()["usd"], _cost()["unpriced_tokens"], _cost()["answers"]) == (1.0, 700, 2)


def test_a_model_without_a_price_of_a_known_family_is_counted_at_the_newest_of_it_and_named(records):
    _record(records, "one", [_answer("a", model="claude-opus-9-0")])
    prices = {**PRICES, "models": {**PRICES["models"], "claude-opus-5-6": PRICES["models"]["model-a"]}}
    found = account_cost("work", SINCE, UNTIL, prices)
    assert (found["usd"], found["unpriced_tokens"], found["usd_by_model"]) == (1.0, 0, {"claude-opus-9-0": 1.0})
    assert found["substituted_models"] == {"claude-opus-9-0": "claude-opus-5-6"}


def test_lines_that_are_no_answer_are_passed_over(records):
    _record(records, "one", [{"type": "user", "message": {"id": "u"}}, '{"type": "assistant", cut', '["assistant"]',
                             {**_answer("no-time"), "timestamp": None}, _answer("a")])
    _record(records, "silent", [{"type": "user", "message": {"content": "assistant"}}])
    assert (_cost()["answers"], _cost()["sessions"]) == (1, 1)


def test_a_file_two_paths_lead_to_is_read_once(records):
    path = _record(records, "one", [_answer("a")])
    (path.parent / "linked.jsonl").symlink_to(path)
    assert (_cost()["usd"], _cost()["sessions"]) == (1.0, 1)


def _owner(login: str) -> dict:
    """The note Claude Code writes into a record of the login it runs on."""
    return {"type": "session-owner", "accountUuid": f"uuid-{login}", "organizationUuid": f"org-{login}"}


def _log_in(folder, login: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".claude.json").write_text(json.dumps(
        {"oauthAccount": {"accountUuid": f"uuid-{login}", "organizationUuid": f"org-{login}"}}), encoding="utf-8")


@pytest.fixture
def shared(records, tmp_path):
    """The one records folder of both accounts (`personal`'s is a link to `work`'s), each logged in as itself."""
    (tmp_path / "home" / ".claude" / "projects").rmdir()
    (tmp_path / "home" / ".claude" / "projects").symlink_to(records)
    _log_in(tmp_path / "work", "work")
    (tmp_path / "home" / ".claude.json").write_text(json.dumps(
        {"oauthAccount": {"accountUuid": "uuid-personal", "organizationUuid": "org-personal"}}), encoding="utf-8")
    return records


def _split() -> dict:
    """The answers of each account and of no account, with the accounts a sum is shared with."""
    work, own = _cost("work"), _cost("personal")
    assert (work["unattributed_answers"], work["unattributed_usd"]) == (own["unattributed_answers"], own["unattributed_usd"])
    assert work["shared_with"] == own["shared_with"] == []
    return {"work": work["answers"], "personal": own["answers"], "none": work["unattributed_answers"]}


def test_in_a_shared_folder_a_conversation_of_one_account_is_counted_for_it_alone(shared, tmp_path):
    _record(shared, "one", [_answer("a", SINCE + 100, by="one"), _answer("b", SINCE + 200, by="one")])
    _limit_rows(tmp_path, ("one", "work", SINCE + 101), ("one", "work", SINCE + 201))
    assert _split() == {"work": 2, "personal": 0, "none": 0}


def test_a_conversation_moved_on_the_way_is_split_by_when_each_answer_was_given(shared, tmp_path):
    _record(shared, "one", [_answer("a", SINCE + 100, by="one"), _answer("b", SINCE + 300, by="one")])
    _limit_rows(tmp_path, ("one", "personal", SINCE + 101), ("one", "work", SINCE + 299))
    assert _split() == {"work": 1, "personal": 1, "none": 0}
    assert (_cost("work")["usd"], _cost("personal")["usd"]) == (1.0, 1.0)


def test_in_a_shared_folder_an_answer_nothing_tells_the_account_of_is_counted_for_neither(shared):
    _record(shared, "one", [_answer("a")])
    assert _split() == {"work": 0, "personal": 0, "none": 1}
    assert (_cost()["usd"], _cost()["unattributed_usd"]) == (0.0, 1.0)


def test_without_a_row_of_the_log_the_login_the_record_notes_tells_the_account(shared):
    _record(shared, "one", [_owner("work"), _answer("a"), _answer("b"), _owner("work")])
    _record(shared, "two", [_owner("personal"), _answer("c")])
    assert _split() == {"work": 2, "personal": 1, "none": 0}


def test_an_answer_between_the_notes_of_two_logins_is_of_neither(shared):
    """A process that takes a conversation over may answer before it notes its login."""
    _record(shared, "one", [_owner("personal"), _answer("a"), _owner("personal"), _answer("b"), _owner("work"),
                            _answer("c")])
    assert _split() == {"work": 1, "personal": 1, "none": 1}


def test_the_log_is_believed_over_the_note_of_the_record(shared, tmp_path):
    _record(shared, "one", [_owner("personal"), _answer("a", SINCE + 100, by="one")])
    _limit_rows(tmp_path, ("one", "work", SINCE + 100))
    assert _split() == {"work": 1, "personal": 0, "none": 0}


def test_a_copy_takes_the_login_of_the_record_it_was_first_written_into(shared):
    _record(shared, "first", [_owner("personal"), _answer("a", by="first")], written_at=SINCE + 20)
    _record(shared, "carried-on", [_answer("a", by="first"), _owner("work"), _answer("b", by="carried-on")],
            written_at=SINCE + 30)
    assert _split() == {"work": 1, "personal": 1, "none": 0}


def test_two_accounts_of_one_login_cannot_be_told_apart_and_are_named(shared, tmp_path):
    _log_in(tmp_path / "work", "personal")
    _record(shared, "one", [_answer("a")])
    assert (_cost()["usd"], _cost()["shared_with"]) == (1.0, ["personal"])
    assert (_cost("personal")["usd"], _cost("personal")["shared_with"]) == (1.0, ["work"])


def _read_nothing_yet(patch) -> None:
    """Drop everything the process keeps of records and logs, for the length of `patch`."""
    patch.setattr(cost_mod, "_record_answers", {})
    patch.setattr(cost_mod, "_settled", SettledAccounts())
    patch.setattr(accounts_mod, "_record_logins", {})
    patch.setattr(accounts_mod, "_usage_logs", {})


@pytest.fixture(autouse=True)
def nothing_kept(monkeypatch):
    _read_nothing_yet(monkeypatch)


def _both(monkeypatch, since: int = SINCE, until: int = UNTIL, prices: dict = PRICES) -> dict:
    """The answers of both accounts as the process that has looked before gives them, checked to be what one that has
    read nothing yet gives."""
    kept = {name: account_cost(name, since, until, prices) for name in ("work", "personal")}
    with monkeypatch.context() as patch:
        _read_nothing_yet(patch)
        assert kept == {name: account_cost(name, since, until, prices) for name in ("work", "personal")}
    return kept


def _counts(monkeypatch, **span) -> tuple[int, int, int]:
    """(answers of `work`, of `personal`, of neither), kept and read anew alike."""
    found = _both(monkeypatch, **span)
    return found["work"]["answers"], found["personal"]["answers"], found["work"]["unattributed_answers"]


def _append(path, text: str, written_at: float = SINCE + 20) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)
    os.utime(path, (written_at, written_at))


def test_lines_added_after_a_look_are_taken_up(records, monkeypatch):
    path = _record(records, "one", [_answer("a")])
    assert _counts(monkeypatch) == (1, 0, 0)
    line = json.dumps(_answer("b", model="model-b"))
    _append(path, line[:20])
    assert _counts(monkeypatch) == (1, 0, 0)
    _append(path, line[20:] + "\n" + json.dumps(_answer("a", SINCE + 5)) + "\n")
    assert _counts(monkeypatch) == (2, 0, 0)
    assert _cost()["usd"] == 3.0


def test_a_record_made_shorter_or_replaced_is_read_again(records, monkeypatch):
    path = _record(records, "one", [_answer("a"), _answer("b")])
    assert _counts(monkeypatch) == (2, 0, 0)
    _record(records, "one", [_answer("c", model="model-b")])
    assert (_counts(monkeypatch), _cost()["usd"]) == ((1, 0, 0), 2.0)
    other = _record(records, "one.new", [_answer("d"), _answer("e"), _answer("f")])
    os.replace(other, path)
    assert (_counts(monkeypatch), _cost()["usd"]) == ((3, 0, 0), 3.0)


def test_a_copy_that_appears_later_takes_its_answers_with_it(records, personal, tmp_path, monkeypatch):
    """The copy comes after the original in the order of paths: only the records that hold the answer are others."""
    _record(personal, "first", [_answer("a", SINCE + 100, by="first")])
    _limit_rows(tmp_path, ("stranger", "work", SINCE + 100))
    assert _counts(monkeypatch) == (0, 1, 0)
    with (tmp_path / "rate-limits.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps({"session_id": "moved", "account_id": "work", "timestamp": SINCE + 101}) + "\n")
    assert _counts(monkeypatch) == (0, 1, 0)
    _record(records, "moved", [_answer("a", SINCE + 100, by="first")])
    assert _counts(monkeypatch) == (1, 0, 0)


def test_an_account_that_logs_in_as_another_is_told_anew(shared, tmp_path, monkeypatch):
    _record(shared, "one", [_owner("work"), _answer("a")])
    assert _counts(monkeypatch) == (1, 0, 0)
    _log_in(tmp_path / "work", "someone-else")
    assert _counts(monkeypatch) == (0, 0, 1)


def test_other_accounts_in_the_settings_are_told_anew(records, monkeypatch, tmp_path):
    _record(records, "one", [_answer("a")])
    assert _counts(monkeypatch) == (1, 0, 0)
    use_accounts(monkeypatch, {"work": {"env": {"CLAUDE_CONFIG_DIR": str(tmp_path / "elsewhere")}},
                               "personal": {"env": {"CLAUDE_CONFIG_DIR": str(tmp_path / "work")}}})
    config_mod.get_config()["rate_limits_log"] = str(tmp_path / "rate-limits.jsonl")
    assert _counts(monkeypatch) == (0, 1, 0)


def test_a_note_that_takes_a_login_back_is_followed(shared, monkeypatch):
    path = _record(shared, "one", [_owner("work"), _answer("a")])
    assert _counts(monkeypatch) == (1, 0, 0)
    _append(path, json.dumps(_owner("personal")) + "\n")
    assert _counts(monkeypatch) == (0, 0, 1)


def test_a_usage_log_written_anew_is_followed(shared, tmp_path, monkeypatch):
    _record(shared, "one", [_answer("a", SINCE + 100, by="one")])
    _limit_rows(tmp_path, ("one", "personal", SINCE + 100), ("one", "personal", SINCE + 400))
    assert _counts(monkeypatch) == (0, 1, 0)
    _limit_rows(tmp_path, ("one", "work", SINCE + 100))
    assert _counts(monkeypatch) == (1, 0, 0)


def test_a_row_written_after_a_look_tells_an_answer_still_new(shared, tmp_path, monkeypatch):
    now = int(time.time())
    _record(shared, "one", [_answer("a", now - 5, by="one")], written_at=now)
    span = {"since": now - 100, "until": now + 100}
    _limit_rows(tmp_path, ("stranger", "work", now - 5))
    assert _counts(monkeypatch, **span) == (0, 0, 1)
    with (tmp_path / "rate-limits.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps({"session_id": "one", "account_id": "personal", "timestamp": now - 4}) + "\n")
    assert _counts(monkeypatch, **span) == (0, 1, 0)


def test_an_answer_is_timed_by_its_first_line_within_the_span(shared, tmp_path, monkeypatch):
    """The row is within reach of the second line alone."""
    _record(shared, "one", [_answer("a", SINCE - 1, by="one"), _answer("a", SINCE + 100, by="one")])
    _limit_rows(tmp_path, ("one", "personal", SINCE + 130))
    assert _counts(monkeypatch) == (0, 1, 0)
    assert _counts(monkeypatch, since=SINCE - 10) == (0, 0, 1)
    assert _counts(monkeypatch) == (0, 1, 0)


def test_another_table_of_prices_is_figured_anew(records, monkeypatch):
    _record(records, "one", [_answer("a")])
    assert _cost()["usd"] == 1.0
    dearer = {**PRICES, "models": {"model-a": PRICES["models"]["model-b"]}}
    assert _both(monkeypatch, prices=dearer)["work"]["usd"] == 2.0
    assert _both(monkeypatch)["work"]["usd"] == 1.0


def test_a_record_no_request_has_asked_for_in_a_day_is_forgotten(records, monkeypatch):
    old = _record(records, "old", [_answer("a")], written_at=SINCE + 10)
    recent = _record(records, "recent", [_answer("b")], written_at=SINCE + 500)
    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    assert _cost()["answers"] == 2
    clock[0] += cost_mod.FORGET_AFTER_SEC - 1
    account_cost("work", SINCE + 100, UNTIL, PRICES)
    assert set(cost_mod._record_answers) == {str(old), str(recent)}
    clock[0] += 2
    account_cost("work", SINCE + 100, UNTIL, PRICES)
    assert set(cost_mod._record_answers) == {str(recent)}
    assert _cost()["answers"] == 2
