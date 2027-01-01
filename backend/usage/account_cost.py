"""What the conversations of one account cost on this machine within a span of time, summed from the conversation
records and the table of model prices. The answer holds sums and counts only: no text, title, path or session id.
Called by `routes/usage_cost.py`, for this machine's own answer and for the one another machine asks.

An answer counts once on this machine however many records hold a copy of it, and for the account its conversation was
on when it was given (`answer_accounts.py`), so that the sums of the accounts and of the answers no account is told for
add up to the sum of all. So the records of every account are read, whichever is asked about.
`record_cost.spent` counts the work of one ticket from the records it is handed and asks nothing about accounts, so the
two are not one function.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime

from backend._common import config as _config
from backend.usage.answer_accounts import counted_answers, records_since
from backend.usage.model_cost import TOKEN_FIELDS, answer_cost, priced_as

logger = logging.getLogger(__name__)

#: The decimals a sum of USD is answered with
USD_DECIMALS = 4


@dataclass(frozen=True)
class _Answer:
    """One answer as a record holds it. `producer` is the session that made it: the row's `session_id`, which a copy
    keeps (the `sessionId` beside it is rewritten to the copy's own). "" in a row without it."""

    message_id: str
    at: float
    model: str
    usage: dict
    producer: str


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
    held = {record: _answers(record.path, since, until) for record in records_since(since)}
    counted = counted_answers(held).values()
    own = [found for found in counted if account in found.accounts]
    usd, unpriced_tokens, usd_by_model = _priced([found.copy for found in own], prices)
    unattributed = [found.copy for found in counted if not found.accounts]
    return {"account": account, "since": since, "until": until,
            "usd": round(usd, USD_DECIMALS), "sessions": len({found.record for found in own}), "answers": len(own),
            "unpriced_tokens": unpriced_tokens,
            "usd_by_model": {model: round(value, USD_DECIMALS) for model, value in sorted(usd_by_model.items())},
            "shared_with": [name for name in _config.ACCOUNTS
                            if name != account and any(name in found.accounts for found in own)],
            "substituted_models": {model: stood_in for model in sorted(usd_by_model)
                                   if (stood_in := priced_as(model, prices)) != model},
            "unattributed_usd": round(_priced(unattributed, prices)[0], USD_DECIMALS),
            "unattributed_answers": len(unattributed)}


def _answers(path: str, since: int, until: int) -> list[_Answer]:
    """The answers of one record within the span, each once. A record that cannot be read to its end gives none."""
    answers: dict[str, _Answer] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"assistant"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or row.get("type") != "assistant":
                    continue
                message = row.get("message") if isinstance(row.get("message"), dict) else {}
                message_id = str(message.get("id") or "")
                if message_id in answers:
                    continue
                at = _epoch(row.get("timestamp"))
                if at is None or not since <= at < until:
                    continue
                usage = message.get("usage") if isinstance(message.get("usage"), dict) else {}
                answers[message_id] = _Answer(message_id, at, str(message.get("model") or ""), usage,
                                              str(row.get("session_id") or ""))
    except OSError:
        logger.info("record not read for cost: %s", path, exc_info=True)
        return []
    return list(answers.values())


def _priced(answers: list[_Answer], prices: dict) -> tuple[float, int, dict[str, float]]:
    """The USD of `answers`, the tokens of those whose model has no price, and the USD by model."""
    usd, unpriced_tokens = 0.0, 0
    usd_by_model: dict[str, float] = {}
    for answer in answers:
        cost = answer_cost(answer.usage, answer.model, prices)
        if cost is None:
            unpriced_tokens += sum(int(answer.usage.get(name) or 0) for name in TOKEN_FIELDS)
        elif cost:
            usd += cost
            usd_by_model[answer.model] = usd_by_model.get(answer.model, 0.0) + cost
    return usd, unpriced_tokens, usd_by_model


def _epoch(stamp: object) -> float | None:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
