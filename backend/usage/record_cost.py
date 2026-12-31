"""Reads what the cost of a tab's work is made of: the answers in its conversation records within spans of time, the table
of model prices (the file `model_prices` names, TOML) and the measure of the official usage window (the file
`usage_yardstick` names: a JSON object `{"<account id>:…": <USD that make 1% of the account's 7-day window>}`). A file that
is not set or cannot be read gives nothing, never a guess. Called by `tickets/ticket_tally_line.py`,
`deck/doors/actual_fill.py` and `child_watch/usage_sensors.py`.
"""
from __future__ import annotations

import json
import logging
import tomllib
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from backend.usage.model_cost import answer_cost, priced_as

logger = logging.getLogger(__name__)


def load_prices(path: str) -> dict | None:
    """The table of prices, or None when `path` is empty or cannot be read as one."""
    if not path:
        return None
    try:
        table = tomllib.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("model_prices cannot be read: %s", path, exc_info=True)
        return None
    return table if isinstance(table.get("models"), dict) else None


def load_usd_per_percent(path: str, account: str) -> float | None:
    """How many USD make 1% of the account's 7-day window, or None when it is not known."""
    if not path or not account:
        return None
    try:
        measures = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        found = [value for key, value in measures.items() if key.split(":", 1)[0] == account]
    except (OSError, ValueError, AttributeError):
        return None
    value = found[-1] if found else None
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def _moment(stamp: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


class Answer(NamedTuple):
    """An answer a conversation record holds: `id` of its message, the time it was given, its cost in USD (None =
    its model has no price), its model, the model whose price it was counted at instead of its own (None when it was
    counted at its own, or not counted), and the session that made it (the row's `session_id`, which a copy of the line
    keeps; "" in a row without it)."""

    id: object
    at: datetime
    cost: float | None
    model: str
    substitute: str | None
    producer: str = ""


class Read(NamedTuple):
    """An answer and the record it was read from."""

    record: Path
    answer: Answer


class Spent(NamedTuple):
    """What answers add up to: the USD, how many have no price and the models of those (sorted), and each model that was
    counted at another's price (`{model: the model whose price}`)."""

    usd: float
    unpriced: int
    unpriced_models: tuple[str, ...]
    substituted: dict[str, str]


def answer_of(line: str, prices: dict) -> Answer | None:
    """The answer a line of a record holds, None when the line is no answer or has no time with a zone."""
    if '"assistant"' not in line:
        return None
    try:
        row = json.loads(line)
    except ValueError:
        return None
    return answer_of_row(row, prices) if isinstance(row, dict) else None


def answer_of_row(row: dict, prices: dict) -> Answer | None:
    """`answer_of` for a line that is read already (`assistant_rows`)."""
    message = row.get("message")
    if not isinstance(message, dict) or row.get("type") != "assistant":
        return None
    at = _moment(row.get("timestamp"))
    if at is None:
        return None
    model = str(message.get("model") or "")
    cost = answer_cost(message.get("usage") or {}, model, prices)
    stood_in = priced_as(model, prices) if cost else None
    return Answer(message.get("id"), at, cost, model, stood_in if stood_in != model else None, str(row.get("session_id") or ""))


def assistant_rows(record: Path) -> Iterator[dict]:
    """The lines of the record that may be answers, read into objects, in their order. A byte that is not UTF-8 is read
    as a replacement character, so that one broken line costs only itself. A record that cannot be read ends where it
    failed."""
    try:
        with record.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"assistant"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    yield row
    except OSError:
        logger.info("record not read for its answers: %s", record, exc_info=True)


def answers_within(records: Iterable[Path], spans: list[tuple[datetime, datetime]], prices: dict,
                   *, read: Callable[[Path], Iterable[Answer]] | None = None) -> list[Read]:
    """The answers the records hold within any of `spans`, each
    once even when two records hold it (= a resumed or forked conversation copies lines). `read` gives the answers of a
    record, in the order of its lines, for a caller that keeps what it has read; None reads the file."""
    seen: set[object] = set()
    found: list[Read] = []
    for record in records:
        answers = (answer for row in assistant_rows(record) if (answer := answer_of_row(row, prices)) is not None) \
            if read is None else read(record)
        for answer in answers:
            if answer.id in seen or not any(start <= answer.at < end for start, end in spans):
                continue
            seen.add(answer.id)
            found.append(Read(record, answer))
    return found


def add_up(read: Iterable[Read]) -> Spent:
    """What the answers of `read` cost together."""
    usd, unpriced = 0.0, 0
    unpriced_models: set[str] = set()
    substituted: dict[str, str] = {}
    for _record, answer in read:
        if answer.cost is None:
            unpriced += 1
            unpriced_models.add(answer.model)
            continue
        usd += answer.cost
        if answer.substitute is not None:
            substituted[answer.model] = answer.substitute
    return Spent(usd, unpriced, tuple(sorted(unpriced_models)), substituted)


def spent(records: Iterable[Path], spans: list[tuple[datetime, datetime]], prices: dict) -> Spent:
    """What the answers the records hold within any of `spans` add up to (`answers_within`)."""
    return add_up(answers_within(records, spans, prices))
