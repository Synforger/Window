"""Evaluates a `${{ }}` expression of a GitHub Actions workflow file, for the tests of the workflows."""
from __future__ import annotations

import json
import re


def evaluate(expression: str, values: dict, *, failed: bool = False):
    """The value of a `${{ }}` expression, for the operators and functions the workflows use.
    A name `values` does not hold is empty, as in GitHub Actions."""
    body = expression.strip().removeprefix("${{").removesuffix("}}")
    body = re.sub(r"!(?!=)", " not ", body.replace("&&", " and ").replace("||", " or "))
    body = re.sub(r"\b(?:github|needs|steps)\.[\w.]+", lambda name: f"value({name[0]!r})", body)
    functions = {
        "value": lambda name: values.get(name, ""),
        "cancelled": lambda: False,
        "failure": lambda: failed,
        "startsWith": lambda text, prefix: text.startswith(prefix),
        "contains": lambda items, item: item in items,
        "fromJSON": json.loads,
    }
    return eval(body.strip(), {"__builtins__": {}}, functions)
