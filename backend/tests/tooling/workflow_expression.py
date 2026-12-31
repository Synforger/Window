"""Evaluates a `${{ }}` expression of a GitHub Actions workflow file, for the tests of the workflows."""
from __future__ import annotations

import json
import re


class _Null:
    """A value that is not there, such as an output of a skipped step. GitHub compares it as the number 0, and so finds
    it equal to `''` and to `'0'`."""

    def __eq__(self, other: object) -> bool:
        if isinstance(other, _Null) or other == "":
            return True
        try:
            return float(other) == 0
        except (TypeError, ValueError):
            return False

    def __bool__(self) -> bool:
        return False


def evaluate(expression: str, values: dict, *, failed: bool = False):
    """The value of a `${{ }}` expression, for the operators and functions the workflows use.
    A name `values` does not hold is null, as in GitHub Actions."""
    body = expression.strip().removeprefix("${{").removesuffix("}}")
    body = re.sub(r"!(?!=)", " not ", body.replace("&&", " and ").replace("||", " or "))
    body = re.sub(r"\b(?:github|needs|steps)\.[\w.]+", lambda name: f"value({name[0]!r})", body)
    functions = {
        "value": lambda name: values.get(name, _Null()),
        "cancelled": lambda: False,
        "failure": lambda: failed,
        "startsWith": lambda text, prefix: (text or "").startswith(prefix),
        "contains": lambda items, item: item in items,
        "fromJSON": json.loads,
    }
    return eval(body.strip(), {"__builtins__": {}}, functions)
