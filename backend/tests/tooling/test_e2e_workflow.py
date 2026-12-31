"""When the end-to-end workflow (`.github/workflows/e2e.yml`) runs its scenarios: every night over develop's newest commit
unless a run already covered that commit, on the release pull request into main, and on no other pull request.

The conditions are evaluated as the file writes them, with the values each case gives them."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[3] / ".github/workflows/e2e.yml"
NIGHT = {"github.event_name": "schedule", "github.event.repository.private": False}
RELEASE = {"github.event_name": "pull_request", "github.head_ref": "release/v1.2.3", "github.event.repository.private": False}
ORDINARY = {**RELEASE, "github.head_ref": "feature/something"}
EARLIER = "steps.ended.outputs.conclusion"


def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def evaluate(expression: str, values: dict, *, failed: bool = False):
    """The value of a `${{ }}` expression of GitHub Actions, for the operators and functions this workflow uses.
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


def step(name: str) -> dict:
    return next(each for each in workflow()["jobs"]["night"]["steps"] if each.get("name") == name)


def test_it_starts_every_night_and_on_pull_requests_into_main_and_not_by_hand():
    triggers = workflow()[True]  # YAML reads the key `on` as true
    assert triggers == {"pull_request": {"branches": ["main"]}, "schedule": [{"cron": "17 19 * * *"}]}


@pytest.mark.parametrize(
    ("event", "asks_about_the_night", "outputs", "runs_scenarios"),
    [
        (NIGHT, True, {"needs.night.outputs.run": "true"}, True),
        (NIGHT, True, {"needs.night.outputs.run": "false"}, False),
        (RELEASE, False, {}, True),
        (ORDINARY, False, {}, False),
        ({**NIGHT, "github.event.repository.private": True}, False, {}, False),
        ({**RELEASE, "github.event.repository.private": True}, False, {}, False),
    ],
    ids=["night", "night-nothing-new", "release", "ordinary", "private-night", "private-release"],
)
def test_which_jobs_run(event, asks_about_the_night, outputs, runs_scenarios):
    jobs = workflow()["jobs"]
    assert bool(evaluate(jobs["night"]["if"], event)) is asks_about_the_night
    assert bool(evaluate(jobs["e2e"]["if"], {**event, **outputs})) is runs_scenarios


def test_a_night_that_could_not_tell_runs_no_scenario():
    values = {**NIGHT, "needs.night.outputs.run": "true"}
    assert not evaluate(workflow()["jobs"]["e2e"]["if"], values, failed=True)


@pytest.mark.parametrize(
    ("earlier", "tested_tonight", "stays_red"),
    [
        ("", True, False),
        ("cancelled", True, False),
        ("success", False, False),
        ("failure", False, True),
        ("timed_out", False, True),
        ("startup_failure", False, True),
    ],
)
def test_the_earlier_run_over_the_commit_decides_the_night(earlier, tested_tonight, stays_red):
    values = {EARLIER: earlier}
    assert evaluate(workflow()["jobs"]["night"]["outputs"]["run"], values) is tested_tonight
    assert evaluate(step("Mark this commit as tested")["if"], values) is tested_tonight
    assert evaluate(step("Stay red while the run over this commit is red")["if"], values) is stays_red


def test_the_night_tests_the_commit_it_marked_and_a_pull_request_its_own():
    checkout = workflow()["jobs"]["e2e"]["steps"][0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["ref"] == "${{ needs.night.outputs.commit }}"


def test_only_a_newer_push_to_a_pull_request_cancels_a_run():
    concurrency = workflow()["concurrency"]
    assert concurrency["group"] == "e2e-${{ github.ref }}"  # a night's ref is main, a pull request's its merge ref
    assert evaluate(concurrency["cancel-in-progress"], RELEASE) is True
    assert evaluate(concurrency["cancel-in-progress"], NIGHT) is False
