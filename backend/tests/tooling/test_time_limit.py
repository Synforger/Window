"""The limit of one test (`backend/tests/time_limit.py`): longer on a busy machine and on a CI runner, and a test that hangs
still fails at it. No load is put on the machine: the function that reads the load is replaced."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend.tests import time_limit

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]

# The inner run: a configured limit of 0.5 s on a machine said to have 20 runnable processes per CPU, so 10 s. What must pass
# has seconds to spare, so that a runner that stalls for a moment does not turn it red.
INNER_TESTS = """
import time
import pytest

def test_slower_than_the_configured_limit():
    time.sleep(0.8)

@pytest.mark.timeout(0.1)
def test_hangs():
    time.sleep(30)

@pytest.mark.timeout(0.3)
def test_slower_than_its_own_mark():
    time.sleep(0.5)
"""


def _run_inner(tmp_path: Path, *options: str) -> dict[str, str]:
    """pytest over `INNER_TESTS` with the hook, on a busy machine; the outcome of each test by its name."""
    (tmp_path / "pytest.ini").write_text("[pytest]\ntimeout = 0.5\n", encoding="utf-8")
    (tmp_path / "conftest.py").write_text(
        "from backend.tests import time_limit\n"
        "from backend.tests.time_limit import pytest_runtest_protocol  # noqa: F401\n"
        "time_limit.read_load_ratio = lambda: 20.0\n", encoding="utf-8")
    (tmp_path / "test_inner.py").write_text(INNER_TESTS, encoding="utf-8")
    left_out = {time_limit.CI_VARIABLE, "PYTEST_TIMEOUT", "PYTEST_ADDOPTS"}
    environment = {name: value for name, value in os.environ.items() if name not in left_out}
    environment["PYTHONPATH"] = str(REPOSITORY_ROOT)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-rA", "-p", "no:cacheprovider", "-c", "pytest.ini", *options, "test_inner.py"],
        cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=60)
    outcomes = {}
    for line in done.stdout.splitlines():
        word, _, rest = line.partition(" ")
        if word in ("PASSED", "FAILED") and "::" in rest:
            outcomes[rest.split("::")[1].split(" ")[0]] = word
    assert outcomes, done.stdout + done.stderr
    return outcomes


def test_on_a_busy_machine_a_slow_test_passes_and_a_hung_one_still_fails(tmp_path):
    assert _run_inner(tmp_path) == {"test_slower_than_the_configured_limit": "PASSED", "test_hangs": "FAILED",
                                    "test_slower_than_its_own_mark": "PASSED"}


def test_a_limit_given_on_the_command_line_stands(tmp_path):
    outcomes = _run_inner(tmp_path, "--timeout", "0.5", "-k", "slower_than_the_configured_limit")
    assert outcomes == {"test_slower_than_the_configured_limit": "FAILED"}


def test_a_run_without_the_timeout_plugin_has_no_limit_and_does_not_break(tmp_path):
    outcomes = _run_inner(tmp_path, "-p", "no:timeout", "-k", "slower_than_the_configured_limit")
    assert outcomes == {"test_slower_than_the_configured_limit": "PASSED"}


@pytest.mark.parametrize(("limit_sec", "load_ratio", "expected_sec"), [
    (8, 1.0, 8),       # a quiet machine: the limit as it is
    (8, 4.0, 32),      # 32 runnable processes on 8 CPUs
    (22, 1.5, 33),     # a CI runner that is busy
    (8, 30.0, time_limit.LONGEST_STRETCHED_SEC),
    (90, 4.0, 90),     # a mark longer than the longest stretch keeps its own seconds
])
def test_the_limit_grows_with_the_load_up_to_a_minute(limit_sec, load_ratio, expected_sec):
    assert time_limit.stretch(limit_sec, load_ratio) == expected_sec


@pytest.mark.parametrize(("load", "cpu_count", "expected"), [(32.0, 8, 4.0), (2.0, 8, 1.0), (6.0, None, 6.0)])
def test_the_load_ratio_is_the_one_minute_load_over_the_cpus_and_never_under_one(monkeypatch, load, cpu_count, expected):
    monkeypatch.setattr(time_limit.os, "getloadavg", lambda: (load, 0.0, 0.0), raising=False)
    monkeypatch.setattr(time_limit.os, "cpu_count", lambda: cpu_count)
    assert time_limit.read_load_ratio() == expected


@pytest.mark.parametrize(("marked_sec", "environment", "expected_sec"), [
    (None, {}, 8),
    (None, {time_limit.CI_VARIABLE: "true"}, time_limit.CI_TIMEOUT_SEC),
    (60, {time_limit.CI_VARIABLE: "true"}, 60),
    (30, {}, 30),
])
def test_a_ci_runner_has_a_longer_limit_and_a_mark_stays_what_it_says(marked_sec, environment, expected_sec):
    assert time_limit.limit_before_stretch(marked_sec, 8, environment) == expected_sec
