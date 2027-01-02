"""Run one bats file in its own process and read its TAP result: the part of the bats runner that touches a process.

Used by run_bats.py, which decides which files run beside each other and which run again.
"""

from __future__ import annotations

import re
import subprocess
import time
from typing import NamedTuple

# A TAP result line with --timing: `ok 3 name in 186ms`, or `not ok 3 name in 2004ms # timeout after 2s`.
RESULT_LINE = re.compile(r"^(?P<not>not )?ok \d+ (?P<name>.+?) in (?P<milliseconds>\d+)ms\b(?P<rest>.*)$")
TIMEOUT_MARK = "# timeout after"
LIMIT_VARIABLE = "BATS_TEST_TIMEOUT"


class CaseResult(NamedTuple):
    """One test of a file. `past_limit` also holds for a test that passed, but not before the limit."""

    name: str
    seconds: float
    passed: bool
    past_limit: bool


class FileResult(NamedTuple):
    """One file's run: the exit code of its bats, what it printed, its tests and its seconds."""

    path: str
    exit_code: int
    output: str
    tests: tuple[CaseResult, ...]
    seconds: float

    def failed_tests(self) -> tuple[CaseResult, ...]:
        """The tests that did not pass."""
        return tuple(test for test in self.tests if not test.passed)

    def tests_past_limit(self) -> tuple[CaseResult, ...]:
        """The tests that reached the limit, stopped by it or passed."""
        return tuple(test for test in self.tests if test.past_limit)

    def is_red_by_limit(self) -> bool:
        """Whether the file is red, a test of it reached the limit, and no test failed in another way.

        A file can be so with every test passed: when a test ends just as its limit does, the signal bats sends at the
        limit can reach the test's shell after its `ok` is printed, and the shell exits with 1.
        """
        return (self.exit_code != 0 and bool(self.tests_past_limit())
                and all(test.past_limit for test in self.failed_tests()))


def read_tests(output: str, limit: float) -> tuple[CaseResult, ...]:
    """The tests of a TAP stream with their seconds; `limit` is the seconds each of them might take."""
    tests = []
    for line in output.splitlines():
        result = RESULT_LINE.match(line)
        if result:
            seconds = int(result["milliseconds"]) / 1000
            passed = not result["not"]
            tests.append(CaseResult(result["name"], seconds, passed,
                                    seconds >= limit if passed else TIMEOUT_MARK in result["rest"]))
    return tuple(tests)


def run_file(path: str, environment: dict[str, str], bats_options: list[str]) -> FileResult:
    """Run one bats file with its own process; its output is kept whole, to be printed when the file is done.

    `environment` holds the limit of a test, in the variable bats reads it from.
    """
    started = time.monotonic()
    completed = subprocess.run(["bats", "--timing", "--formatter", "tap", *bats_options, path], env=environment,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    tests = read_tests(completed.stdout, float(environment[LIMIT_VARIABLE]))
    return FileResult(path, completed.returncode, completed.stdout, tests, time.monotonic() - started)
