"""The estimates the sample notebooks give a task a tab makes when the builder names none: a tab makes no task without its three (`rules/required_fields.py`). The
shares are 0, so that the sums the notebooks name stay what they name; the hours are the low end of the guide, so that no row is marked off it. Used by the
builders of this folder.
"""
from __future__ import annotations

from typing import Any, Mapping

from backend.deck.item import ESTIMATE_FIELDS
from backend.deck.rules.thresholds import TASK_HOURS_MIN
from backend.deck.vocabulary import OPERATOR, Level
from backend.deck.writer import Writer

UNNAMED_ESTIMATES: dict[str, float] = dict(zip(ESTIMATE_FIELDS, (0.0, 0.0, float(TASK_HOURS_MIN))))


def with_estimates(writer: Writer, fields: Mapping[str, Any]) -> dict[str, Any]:
    """`fields` of a row `writer` makes, with `UNNAMED_ESTIMATES` for those it names none of when it is a tab's task for a tier."""
    is_tabs_task = not writer.is_human and fields.get("level") in (Level.TASK, Level.TASK.value) and fields.get("assignee") != OPERATOR
    return {**UNNAMED_ESTIMATES, **fields} if is_tabs_task else dict(fields)
