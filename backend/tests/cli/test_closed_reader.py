"""`tabs` whose output goes to a reader that leaves early (`tabs deck record 12 | head -3`) ends without a traceback."""
import os
import subprocess
import sys

import pytest

from backend.cli import closed_reader
from backend.tests.cli.tabs_harness import TABS, backend, family, tabs  # noqa: F401 (= the fixtures)

#: More text than Python keeps back before it writes, so that the writing itself fails and not only the last flush
LONG_TITLE = "x" * 200_000


def _ended_with_no_reader(family) -> subprocess.CompletedProcess:
    """`tabs children` written into a pipe nobody reads."""
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        return subprocess.run([sys.executable, str(TABS), "children"], stdout=write_end, stderr=subprocess.PIPE, text=True,
                              timeout=60, env=family.env())
    finally:
        os.close(write_end)


@pytest.mark.parametrize("title", ["A", LONG_TITLE], ids=["short", "long"])
def test_a_reader_that_left_ends_the_command_with_no_traceback(family, title):  # noqa: F811
    family.backend.tabs[1]["title"] = title
    done = _ended_with_no_reader(family)
    assert (done.stderr, done.returncode) == ("", closed_reader.READER_LEFT_EXIT)


def test_a_broken_pipe_that_is_not_the_output_is_not_hidden():
    def broken_elsewhere(argv: list[str]) -> int:
        raise BrokenPipeError("a child process that ended")

    with pytest.raises(BrokenPipeError):
        closed_reader.run(broken_elsewhere, [])
