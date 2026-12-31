"""A test that skips without an optional package runs with the package installed: left out it is skipped, and a run that
skipped it reads as one that passed it."""
from __future__ import annotations

import sys
import tomllib
from pathlib import Path

import pytest

from scripts.ci import related_tests, run_tests

ROOT = Path(__file__).resolve().parents[3]
VOICE_CALL_TESTS = "backend/tests/voice_call/test_voice_call.py"
# In two pieces, so that this file is not read as one that asks for a package itself.
CALL = "importor" + "skip"
WITH_VOICE_CALL = ["uv", "run", "--frozen", "--extra", "voice-call", "python"]


def _command_of_backend_run(monkeypatch, root: Path, *files: str) -> list[str]:
    seen: list[list[str]] = []
    monkeypatch.setattr(run_tests, "run", lambda command, folder, label=None: seen.append(command) or 0)
    assert run_tests.run_backend(root, related_tests.Plan(backend_files=files), None, []) == 0
    return seen[0]


def test_the_voice_call_tests_run_with_their_extra_installed(monkeypatch):
    command = _command_of_backend_run(monkeypatch, ROOT, "backend/tests/tooling/test_push_base.py", VOICE_CALL_TESTS)
    assert command[:command.index("-m")] == WITH_VOICE_CALL


def test_a_run_without_such_a_test_installs_nothing(monkeypatch):
    command = _command_of_backend_run(monkeypatch, ROOT, "backend/tests/tooling/test_push_base.py")
    assert command[:command.index("-m")] == [sys.executable]


@pytest.mark.parametrize("line", [f'pytest.{CALL}("pipecat")', f"{CALL}('pipecat.frames')",
                                  f'pytest.{CALL}(\n        "aiohttp", reason="the voice call")'])
def test_a_package_is_read_however_the_call_is_written(line):
    assert run_tests.python_for([line]) == WITH_VOICE_CALL


def test_every_package_a_test_may_skip_without_has_an_extra_of_the_project():
    texts = [path.read_text(encoding="utf-8") for path in (ROOT / "backend/tests").rglob("*.py")]
    asked = set().union(*map(run_tests.optional_packages, texts))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert asked and asked <= set(run_tests.EXTRA_OF_PACKAGE)
    assert set(run_tests.EXTRA_OF_PACKAGE.values()) <= set(project["optional-dependencies"])
