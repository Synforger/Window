"""Say whether a push brings nothing the gates have not passed already. Called by the gates of ci.yml right after
the checkout: on `same=true` in `$GITHUB_OUTPUT` the job's later steps are skipped.

A push is the same only when all of these hold; anything else, an API that does not answer included, runs the gates:

  - the event is a push (the job itself runs on a push to the base branch only) that does not select every test
  - one merged pull request has the pushed commit as its merge commit
  - the pushed commit and the head of that pull request have the same tree
  - on that head, the newest run of every gates check is a success and every gates check of this run's shard count
    is there; a skipped or neutral run is not counted, so a push of the pull request's branch, whose gates are
    skipped, neither passes nor hides the pull request's own run

`GitHub` is asked through `gh api` only, by the one function `ask_github`; the judgement takes that function and
touches no file and no network of its own. It is one file because the gates call it before anything is installed.

Reads GITHUB_EVENT_NAME, GITHUB_REPOSITORY, GITHUB_SHA, TEST_SELECT, TEST_SHARD and GH_TOKEN (through gh); writes
GITHUB_OUTPUT and GITHUB_STEP_SUMMARY. It exits 0 whichever way it decides.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from typing import Callable, Mapping, NamedTuple

API_TIMEOUT_SECONDS = 10
PAGE_SIZE = 100
# A bound on the pages of check runs, far above what a commit of one repository has.
MAX_PAGES = 10
REASON_MAX_CHARS = 200
# The check runs of this workflow: Actions' own, named as the job `gates` or one job of its matrix.
GATES_APP = "github-actions"
GATES_NAME = re.compile(r"gates(?: \([0-9]+/[0-9]+\))?")
NOT_COUNTED = ("skipped", "neutral")

# The path of a GitHub REST endpoint to the JSON it answers.
Ask = Callable[[str], object]


class Verdict(NamedTuple):
    """Whether the gates can be skipped, and why or why not in one phrase."""

    same: bool
    reason: str


class GatesNeeded(Exception):
    """A reason to run the gates; its text is the reason."""


def _text(value: object) -> str:
    """A field of an answer that has to be a word: two missing fields must never compare as equal."""
    if not isinstance(value, str) or not value:
        raise TypeError("not a text")
    return value


def _list(value: object) -> list:
    if not isinstance(value, list):
        raise TypeError("not a list")
    return value


def shard_count(test_shard: str) -> int:
    """The count of gates checks of a run, from the TEST_SHARD of one of its jobs (empty with one job)."""
    if not test_shard:
        return 1
    found = re.fullmatch(r"[0-9]+/([1-9][0-9]*)", test_shard)
    if found is None:
        raise GatesNeeded(f"TEST_SHARD is not k/N: {test_shard}")
    return int(found[1])


def merged_pull(pulls: object, sha: str) -> tuple[int, str]:
    """The number and the head commit of the one pull request that was merged as `sha`."""
    merged = [pull for pull in _list(pulls) if pull["merged_at"] and pull["merge_commit_sha"] == sha]
    if len(merged) != 1:
        raise GatesNeeded(f"{len(merged)} merged pull requests have this commit as their merge, not 1")
    return int(merged[0]["number"]), _text(merged[0]["head"]["sha"])


def check_gates(runs: list, shards: int) -> None:
    """Raise GatesNeeded unless the check runs of a commit show every gates check passed."""
    newest: dict[str, dict] = {}
    for run in runs:
        name = _text(run["name"])
        if run["app"]["slug"] != GATES_APP or not GATES_NAME.fullmatch(name) or run["conclusion"] in NOT_COUNTED:
            continue
        if name not in newest or run["id"] > newest[name]["id"]:
            newest[name] = run
    expected = ["gates"] if shards == 1 else [f"gates ({shard}/{shards})" for shard in range(1, shards + 1)]
    missing = [name for name in expected if name not in newest]
    if missing:
        raise GatesNeeded(f"no result on the pull request's head for {', '.join(missing)}")
    for name, run in sorted(newest.items()):
        if run["conclusion"] != "success":
            raise GatesNeeded(f"{name} on the pull request's head is {run['conclusion'] or run['status']}")


def check_runs(ask: Ask, repository: str, sha: str) -> list:
    """Every check run of a commit, page by page."""
    runs: list = []
    for page in range(1, MAX_PAGES + 1):
        answer = ask(f"repos/{repository}/commits/{sha}/check-runs?per_page={PAGE_SIZE}&page={page}")
        found = _list(answer["check_runs"])
        runs += found
        if len(found) < PAGE_SIZE:
            return runs
    raise GatesNeeded(f"more than {MAX_PAGES * PAGE_SIZE} check runs on the pull request's head")


def _proof(environment: Mapping[str, str], ask: Ask) -> str:
    """The phrase that says why the push is the same; GatesNeeded when it is not."""
    event = environment.get("GITHUB_EVENT_NAME", "")
    if event != "push":
        raise GatesNeeded(f"the event is {event or 'unknown'}, not a push")
    if environment.get("TEST_SELECT") == "all":
        raise GatesNeeded("this push selects every test, more than a pull request runs")
    shards = shard_count(environment.get("TEST_SHARD", ""))
    repository, sha = environment.get("GITHUB_REPOSITORY", ""), environment.get("GITHUB_SHA", "")
    number, head = merged_pull(ask(f"repos/{repository}/commits/{sha}/pulls?per_page={PAGE_SIZE}"), sha)
    trees = [_text(ask(f"repos/{repository}/git/commits/{commit}")["tree"]["sha"]) for commit in (sha, head)]
    if trees[0] != trees[1]:
        raise GatesNeeded(f"the tree differs from the head of pull request #{number}")
    check_gates(check_runs(ask, repository, head), shards)
    return f"the tree is that of the head of pull request #{number}, whose gates passed"


def judge(environment: Mapping[str, str], ask: Ask) -> Verdict:
    """The verdict on the push that `environment` describes."""
    try:
        return Verdict(True, _proof(environment, ask))
    except GatesNeeded as needed:
        return Verdict(False, str(needed))
    except (KeyError, TypeError, ValueError, AttributeError):
        return Verdict(False, "an answer of GitHub has another shape")


def ask_github(endpoint: str) -> object:
    """GET one endpoint with `gh api`, waiting no longer than API_TIMEOUT_SECONDS."""
    try:
        answered = subprocess.run(["gh", "api", endpoint], capture_output=True, text=True,
                                  timeout=API_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        raise GatesNeeded(f"GitHub did not answer within {API_TIMEOUT_SECONDS} s") from None
    except OSError:
        raise GatesNeeded("gh cannot be run") from None
    if answered.returncode != 0:
        said = answered.stderr.strip().splitlines()
        raise GatesNeeded(f"gh api failed: {said[-1] if said else f'exit {answered.returncode}'}")
    try:
        return json.loads(answered.stdout)
    except ValueError:
        raise GatesNeeded("an answer of GitHub is not JSON") from None


def _append(variable: str, line: str) -> None:
    """Add a line to the file that an Actions variable names, when it names one."""
    path = os.environ.get(variable)
    if path:
        with open(path, "a", encoding="utf-8") as file:
            file.write(f"{line}\n")


def main() -> int:
    try:
        verdict = judge(os.environ, ask_github)
    except Exception as error:  # whatever goes wrong here, the gates run and the job does not turn red
        verdict = Verdict(False, f"the judgement failed ({type(error).__name__})")
    reason = " ".join(verdict.reason.split())[:REASON_MAX_CHARS]
    line = f"same-tree: {'the gates are skipped' if verdict.same else 'the gates run'}: {reason}"
    print(line)
    _append("GITHUB_OUTPUT", f"same={'true' if verdict.same else 'false'}")
    _append("GITHUB_STEP_SUMMARY", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
