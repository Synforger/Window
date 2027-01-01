"""What the conversations of one account cost on this machine within a span of time, summed from the conversation
records and the table of model prices. The answer holds sums and counts only: no text, title, path or session id.
Called by `routes/usage_cost.py`, for this machine's own answer and for the one another machine asks.

The same account is asked about every few minutes, over records of which little has changed: so what was read of a
record is kept and only what was added is read (`record_answers.py`), and the accounts of answers old enough to stay are
kept too (`settled_accounts.py`). A record no request has asked for in a day is forgotten.

An answer counts once on this machine however many records hold a copy of it, and for the account its conversation was
on when it was given (`answer_accounts.py`), so that the sums of the accounts and of the answers no account is told for
add up to the sum of all. So the records of every account are read, whichever is asked about.
`record_cost.spent` counts the work of one ticket from the records it is handed and asks nothing about accounts, so the
two are not one function.
"""
from __future__ import annotations

import threading
import time

from backend._common import config as _config
from backend.usage.answer_accounts import counted_answers, records_since
from backend.usage.model_cost import TOKEN_FIELDS, answer_cost, priced_as
from backend.usage.record_answers import KeptAnswer, RecordAnswers, usage_of
from backend.usage.settled_accounts import SettledAccounts

#: The decimals a sum of USD is answered with
USD_DECIMALS = 4
#: What was read of a record is dropped when no request has asked for it for this long
FORGET_AFTER_SEC = 24 * 3600

_record_answers: dict[str, RecordAnswers] = {}
_settled = SettledAccounts()
#: the table of prices the kept costs were figured with
_prices: dict = {}
#: The requests for two accounts come at once, on threads of their own: one reads, and the other finds it read
_lock = threading.Lock()


def account_cost(account: str, since: int, until: int, prices: dict) -> dict:
    """What the answers of `account` from `since` up to, not including, `until` (epoch seconds) cost.

    → `{"account", "since", "until", "usd", "sessions", "answers", "unpriced_tokens", "usd_by_model", "shared_with",
    "substituted_models", "unattributed_usd", "unattributed_answers"}`.
    `sessions` is the records with at least one answer of the account in the span that is counted in them (a record
    holding only copies counted elsewhere is none), `unpriced_tokens` the tokens of the answers whose model `prices`
    does not hold (their USD is in no sum), and `shared_with` the other accounts that some of these answers are counted
    for too, as they cannot be told apart (one login). `substituted_models` names each model the table does not hold
    that was counted at another's price (`model_cost.priced_as`): its USD in `usd_by_model` is that price's.
    `unattributed_usd` and `unattributed_answers` are the answers of the span that no account is told for: they are in
    no account's sums, and the same whichever account is asked about.
    """
    with _lock:
        prices = _kept_table(prices)
        held = {record: _answers_of(record.path).load(since, until) for record in records_since(since)}
        _forget_unasked()
        counted = counted_answers(held, _settled).values()
        own = [found for found in counted if account in found.accounts]
        usd, unpriced_tokens, usd_by_model = _priced([found.copy for found in own], prices)
        unattributed = [found.copy for found in counted if not found.accounts]
        unattributed_usd = _priced(unattributed, prices)[0]
    return {"account": account, "since": since, "until": until,
            "usd": round(usd, USD_DECIMALS), "sessions": len({found.record.path for found in own}), "answers": len(own),
            "unpriced_tokens": unpriced_tokens,
            "usd_by_model": {model: round(value, USD_DECIMALS) for model, value in sorted(usd_by_model.items())},
            "shared_with": [name for name in _config.ACCOUNTS
                            if name != account and any(name in found.accounts for found in own)],
            "substituted_models": {model: stood_in for model in sorted(usd_by_model)
                                   if (stood_in := priced_as(model, prices)) != model},
            "unattributed_usd": round(unattributed_usd, USD_DECIMALS),
            "unattributed_answers": len(unattributed)}


def _answers_of(path: str) -> RecordAnswers:
    found = _record_answers.get(path)
    if found is None:
        found = _record_answers[path] = RecordAnswers(path)
    return found


def _forget_unasked() -> None:
    oldest = time.monotonic() - FORGET_AFTER_SEC
    unasked = {path for path, kept in _record_answers.items() if kept.loaded_at < oldest}
    for path in unasked:
        del _record_answers[path]
    _settled.remove_records(unasked)


def _kept_table(prices: dict) -> dict:
    """The table the kept costs were figured with when `prices` says the same, else `prices`."""
    global _prices
    if prices != _prices:
        _prices = prices
    return _prices


def _priced(answers: list[KeptAnswer], prices: dict) -> tuple[float, int, dict[str, float]]:
    """The USD of `answers`, the tokens of those whose model has no price, and the USD by model."""
    usd, unpriced_tokens = 0.0, 0
    usd_by_model: dict[str, float] = {}
    for answer in answers:
        if answer.priced_by is not prices:
            answer.cost, answer.priced_by = answer_cost(usage_of(answer), answer.model, prices), prices
        cost = answer.cost
        if cost is None:
            unpriced_tokens += sum(answer.tokens[:len(TOKEN_FIELDS)])
        elif cost:
            usd += cost
            usd_by_model[answer.model] = usd_by_model.get(answer.model, 0.0) + cost
    return usd, unpriced_tokens, usd_by_model
