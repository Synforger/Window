"""How long one test may run: the limit of pytest-timeout, longer on a busy machine and on a CI runner.

`backend/tests/conftest.py` takes the hook below. A fixed number of seconds turned tests that only read the source red on a
loaded machine and on a runner that stalled for a while, though what they check was right. A test that hangs still fails
at the limit, which is never more than `LONGEST_STRETCHED_SEC` unless its own mark says more.

The limit of a test is its mark's seconds, else `timeout` of `pytest.ini` (on a CI runner: `CI_TIMEOUT_SEC`), times the
1-minute load average over the number of CPUs (never under 1), read as each test starts. A limit given on the command
line (`--timeout`) or in `PYTEST_TIMEOUT` stands as given.
"""
from __future__ import annotations

import os
from collections.abc import Iterator, Mapping

import pytest

#: Set to "true" by GitHub Actions on its runners.
CI_VARIABLE = "GITHUB_ACTIONS"
#: The limit of a test with no mark on a CI runner, before the load: 3 × the slowest test of a passing run there, 7.25 s
#: (`test_the_count_sees_a_write_outside_the_root`). Measure again with the durations a run prints.
CI_TIMEOUT_SEC = 22
#: The longest the load makes a limit, so that a hung test does not hold a run for minutes: a run at a load of 20 to 57
#: whose reading tests ran past 8 s passed with 60 s.
LONGEST_STRETCHED_SEC = 60


def stretch(limit_sec: float, load_ratio: float) -> float:
    """`limit_sec` times `load_ratio` (at least 1), up to `LONGEST_STRETCHED_SEC`; never shorter than `limit_sec`."""
    return max(limit_sec, min(limit_sec * load_ratio, LONGEST_STRETCHED_SEC))


def read_load_ratio() -> float:
    """The 1-minute load average over the number of CPUs; 1 when it is less, or where no load average can be read."""
    try:
        load = os.getloadavg()[0]
    except (AttributeError, OSError):   # Windows has no `getloadavg`
        return 1.0
    return max(1.0, load / (os.cpu_count() or 1))


def limit_before_stretch(marked_sec: float | None, configured_sec: float, environment: Mapping[str, str]) -> float:
    """The seconds of a test on a quiet machine: its mark's, else the CI runner's or the configured one."""
    if marked_sec is not None:
        return marked_sec
    return CI_TIMEOUT_SEC if environment.get(CI_VARIABLE) == "true" else configured_sec


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item) -> Iterator[None]:
    """Put a `timeout` mark with the stretched seconds ahead of the test's marks, before pytest-timeout reads them."""
    # `-p no:timeout` leaves no limit to stretch, and no option or ini line of its own to read
    given = not item.config.pluginmanager.hasplugin("timeout") or item.config.getoption("timeout") is not None
    if not given and not os.environ.get("PYTEST_TIMEOUT"):
        mark = item.get_closest_marker("timeout")
        arguments, keywords = (mark.args, mark.kwargs) if mark else ((), {})
        marked_sec = keywords.get("timeout", arguments[0] if arguments else None)
        limit_sec = limit_before_stretch(marked_sec, float(item.config.getini("timeout") or 0), os.environ)
        if limit_sec > 0:   # 0 is no limit
            # the mark's other words (`method`, `func_only`) stay: pytest-timeout reads only the closest mark
            kept = {name: value for name, value in keywords.items() if name != "timeout"}
            seconds = stretch(float(limit_sec), read_load_ratio())
            item.add_marker(pytest.mark.timeout(seconds, *arguments[1:], **kept), append=False)
    yield
