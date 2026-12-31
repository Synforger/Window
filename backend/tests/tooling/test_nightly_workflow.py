"""When the nightly workflow (`.github/workflows/nightly.yml`) starts the night's tests: once a night, whichever of its
triggers arrives first, again after a start that failed, also when started by hand on a marked night, and never while a
CI run of develop has not ended.

The job is walked as GitHub walks it: each step's condition is evaluated as the file writes it, its shell lines are run
by bash, and a failing step ends the job. `gh` is a stand-in that answers from the artifacts and CI runs a case gives it (through
the step's own jq filter) and records what it was asked to start."""
from __future__ import annotations

import functools
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from backend.tests.tooling.workflow_expression import evaluate

WORKFLOW = Path(__file__).resolve().parents[3] / ".github/workflows/nightly.yml"
JAPAN = timezone(timedelta(hours=9))
NOON = datetime(2027, 1, 1, 12, 0, tzinfo=JAPAN)
SCHEDULE = {"github.event_name": "schedule"}
BY_HAND = {"github.event_name": "workflow_dispatch"}
CI_OF_A_PUSH = {"github.event_name": "workflow_run", "github.event.workflow_run.event": "push"}
STARTS = ["e2e.yml --ref main", "ci.yml --ref develop"]

GH = """#!{python}
import json, os, subprocess, sys
arguments = sys.argv[1:]
if arguments[0] == "api":
    name = arguments[1].partition("?name=")[2]
    artifacts = [each for each in json.loads(os.environ["ARTIFACTS"]) if each["name"] == name]
    filtered = arguments[arguments.index("--jq") + 1]
    subprocess.run(["jq", "-r", filtered], input=json.dumps({{"artifacts": artifacts}}), text=True, check=True)
elif arguments[:2] == ["run", "list"]:
    assert arguments[arguments.index("--workflow") + 1] == "ci.yml"
    assert arguments[arguments.index("--branch") + 1] == "develop"
    filtered = arguments[arguments.index("--jq") + 1]
    subprocess.run(["jq", "-r", filtered], input=os.environ["CI_RUNS"], text=True, check=True)
else:
    assert arguments[:2] == ["workflow", "run"]
    if arguments[2] == os.environ["REFUSED"]:
        sys.exit(1)
    with open(os.environ["STARTED"], "a") as started:
        started.write(f"{{arguments[2]}} --ref {{arguments[arguments.index('--ref') + 1]}}\\n")
"""


def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def artifact(name: str, *, from_fork: bool = False) -> dict:
    run = {"id": 7, "repository_id": 1, "head_repository_id": 2 if from_fork else 1}
    return {"name": name, "workflow_run": run}


@pytest.fixture(scope="module")
def stand_in_folder(tmp_path_factory) -> Path:
    """The folder of the stand-in `gh`, written once: macOS checks every new executable the first time it runs."""
    folder = tmp_path_factory.mktemp("gh")
    stand_in = folder / "gh"
    stand_in.write_text(GH.format(python=sys.executable), encoding="utf-8")
    stand_in.chmod(0o755)
    return folder


@pytest.fixture
def run_job(tmp_path, stand_in_folder):
    return functools.partial(_run_job, tmp_path, stand_in_folder)


def _run_job(
    tmp_path: Path,
    stand_in_folder: Path,
    event: dict,
    *,
    now: datetime = NOON,
    artifacts: tuple = (),
    refused: str = "",
    ci_runs: tuple = (),
):
    """(whether the job ended green, the workflows it started, the name of the mark it left or None)."""
    job = workflow()["jobs"]["every-test"]
    values = {"github.event.repository.private": False, **event}
    if not evaluate(job["if"], values):
        return True, [], None
    output, started = tmp_path / "output", tmp_path / "started"
    started.write_text("", encoding="utf-8")
    environment = {
        **os.environ,
        "PATH": f"{stand_in_folder}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "GITHUB_REPOSITORY": "owner/repository",
        "NOW": str(int(now.timestamp())),
        "ARTIFACTS": json.dumps(list(artifacts)),
        "STARTED": str(started),
        "REFUSED": refused,
        "CI_RUNS": json.dumps([{"status": "completed", "event": "push"}, *ci_runs]),
    }

    def filled(text: str) -> str:
        if not text.startswith("${{"):
            return text
        return "" if text == "${{ github.token }}" else evaluate(text, values)

    green, mark = True, None
    for step in job["steps"]:
        if "if" in step and not evaluate(step["if"], values):
            continue
        if "uses" in step:
            assert step["uses"].startswith("actions/upload-artifact@")
            assert (tmp_path / step["with"]["path"]).is_file()
            mark = filled(step["with"]["name"])
            continue
        output.write_text("", encoding="utf-8")
        own = {key: filled(value) for key, value in step.get("env", {}).items()}
        result = subprocess.run(["bash", "-e", "-c", step["run"]], env={**environment, **own}, cwd=tmp_path)
        if result.returncode:
            green = False
            break   # every later step needs success()
        for line in output.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            values[f"steps.{step['id']}.outputs.{key}"] = value
    return green, started.read_text(encoding="utf-8").splitlines(), mark


def test_it_starts_by_the_schedule_by_hand_and_when_ci_ends_on_develop():
    triggers = workflow()[True]  # YAML reads the key `on` as true
    assert triggers == {
        "schedule": [{"cron": "17 18 * * *"}],
        "workflow_dispatch": None,
        "workflow_run": {"workflows": ["CI"], "types": ["completed"], "branches": ["develop"]},
    }


@pytest.mark.parametrize("event", [SCHEDULE, CI_OF_A_PUSH, BY_HAND], ids=["schedule", "ci-ended", "by-hand"])
def test_a_night_without_a_mark_starts_both_and_leaves_the_mark(run_job, event):
    assert run_job(event) == (True, STARTS, "night-2027-01-01")


@pytest.mark.parametrize("event", [SCHEDULE, CI_OF_A_PUSH], ids=["schedule", "ci-ended"])
def test_a_marked_night_starts_nothing_and_ends_green(run_job, event):
    assert run_job(event, artifacts=(artifact("night-2027-01-01"),)) == (True, [], None)


def test_a_start_by_hand_does_not_look_at_the_mark(run_job):
    assert run_job(BY_HAND, artifacts=(artifact("night-2027-01-01"),)) == (True, STARTS, "night-2027-01-01")


@pytest.mark.parametrize(
    "other", [artifact("night-2027-01-01", from_fork=True), artifact("night-2026-12-31")], ids=["fork", "last-night"]
)
def test_a_mark_of_a_fork_or_of_another_night_does_not_count(run_job, other):
    assert run_job(CI_OF_A_PUSH, artifacts=(other,))[1] == STARTS


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch", "schedule"])
def test_the_end_of_a_ci_run_that_no_push_started_starts_nothing(run_job, event):
    values = {**CI_OF_A_PUSH, "github.event.workflow_run.event": event}
    assert run_job(values) == (True, [], None)


@pytest.mark.parametrize("event", [SCHEDULE, CI_OF_A_PUSH, BY_HAND], ids=["schedule", "ci-ended", "by-hand"])
def test_a_private_copy_starts_nothing(run_job, event):
    assert run_job({**event, "github.event.repository.private": True}) == (True, [], None)


@pytest.mark.parametrize(("refused", "started"), [("e2e.yml", []), ("ci.yml", STARTS[:1])], ids=["e2e", "ci"])
def test_a_start_that_fails_leaves_no_mark(run_job, refused, started):
    assert run_job(CI_OF_A_PUSH, refused=refused) == (False, started, None)


@pytest.mark.parametrize(
    ("event", "status"),
    [(SCHEDULE, "in_progress"), (CI_OF_A_PUSH, "queued"), (BY_HAND, "pending")],
    ids=["running", "waiting", "by-hand"],
)
def test_a_ci_run_of_develop_that_has_not_ended_holds_the_night_back(run_job, event, status):
    assert run_job(event, ci_runs=({"status": status, "event": "push"},)) == (True, [], None)


def test_a_pull_request_run_does_not_hold_the_night_back(run_job):
    assert run_job(SCHEDULE, ci_runs=({"status": "in_progress", "event": "pull_request"},))[1] == STARTS


@pytest.mark.parametrize(
    ("hour", "minute", "night"),
    [(3, 16, "night-2026-12-31"), (3, 17, "night-2027-01-01"), (23, 59, "night-2027-01-01")],
)
def test_a_night_turns_at_17_minutes_past_3_in_japan(run_job, hour, minute, night):
    now = datetime(2027, 1, 1, hour, minute, tzinfo=JAPAN)
    assert run_job(SCHEDULE, now=now)[2] == night


def test_only_one_run_judges_the_night_at_a_time_and_none_is_stopped():
    assert workflow()["jobs"]["every-test"]["concurrency"] == {"group": "nightly", "cancel-in-progress": False}
