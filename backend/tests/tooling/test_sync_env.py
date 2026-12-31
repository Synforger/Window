"""A sync takes no package out of an environment another checkout runs from: a worktree that points at one is refused before uv
starts, the clone's own keeps what it does not name, and an environment inside the checkout is synced as it is. The script runs
here in a real clone and a real worktree, with a `uv` that removes a package the way `uv sync` does."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = Path("scripts/ci/sync_env.py")
EXTRA_PACKAGE = "pipecat"
UV_THAT_REMOVES = """#!/bin/sh
echo "$@" >> "$UV_CALLS"
case " $* " in *" --inexact "*) ;; *) rm -rf "$UV_PROJECT_ENVIRONMENT/pipecat" ;; esac
"""


def _git(folder: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null", *arguments],
                   cwd=folder, check=True, capture_output=True)


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    folder = tmp_path / "clone"
    (folder / SCRIPT.parent).mkdir(parents=True)
    shutil.copy(REPO / SCRIPT, folder / SCRIPT)
    _git(folder, "init", "-q")
    _git(folder, "add", ".")
    _git(folder, "commit", "-q", "-m", "start")
    return folder


@pytest.fixture
def worktree(clone: Path, tmp_path: Path) -> Path:
    folder = tmp_path / "worktree"
    _git(clone, "worktree", "add", "-q", str(folder))
    return folder


@pytest.fixture
def production(tmp_path: Path) -> Path:
    """An environment outside every checkout that holds a package of an extra."""
    folder = tmp_path / "envs" / "client"
    (folder / EXTRA_PACKAGE).mkdir(parents=True)
    return folder


def _sync(checkout: Path, environment: Path | None) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the script of `checkout`: how it ended, and the arguments of each uv it started."""
    programs, calls = checkout.parent / "programs", checkout.parent / "calls"
    programs.mkdir()
    (programs / "uv").write_text(UV_THAT_REMOVES, encoding="utf-8")
    (programs / "uv").chmod(0o755)
    variables = {name: value for name, value in os.environ.items() if name != "UV_PROJECT_ENVIRONMENT"}
    variables.update(PATH=f"{programs}:{os.environ['PATH']}", UV_CALLS=str(calls))
    if environment is not None:
        variables["UV_PROJECT_ENVIRONMENT"] = str(environment)
    ended = subprocess.run([sys.executable, str(checkout / SCRIPT)], env=variables, capture_output=True, text=True, check=False)
    return ended, calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []


def test_a_worktree_that_points_at_another_environment_is_refused_before_uv(worktree: Path, production: Path) -> None:
    ended, calls = _sync(worktree, production)
    assert (ended.returncode, calls) == (2, [])
    assert str(production) in ended.stderr and "env -u UV_PROJECT_ENVIRONMENT" in ended.stderr
    assert (production / EXTRA_PACKAGE).is_dir()


def test_a_worktree_whose_venv_is_a_link_to_another_environment_is_refused(worktree: Path, production: Path) -> None:
    (worktree / ".venv").symlink_to(production)
    ended, calls = _sync(worktree, None)
    assert (ended.returncode, calls) == (2, [])


def test_the_clone_keeps_the_packages_it_does_not_name(clone: Path, production: Path) -> None:
    ended, calls = _sync(clone, production)
    assert (ended.returncode, calls) == (0, ["sync --inexact"])
    assert (production / EXTRA_PACKAGE).is_dir()


@pytest.mark.parametrize("environment", [None, Path(".venv")])
def test_an_environment_of_the_checkout_itself_is_synced_as_it_is(worktree: Path, environment: Path | None) -> None:
    ended, calls = _sync(worktree, environment)
    assert (ended.returncode, calls) == (0, ["sync"])


def test_no_command_of_the_repository_syncs_around_the_script() -> None:
    for name in ("Taskfile.yml", "tests/e2e/scripts/heavy-run.sh"):
        lines = (REPO / name).read_text(encoding="utf-8").splitlines()
        commands = [line for line in lines if re.search(r"(^\s*- |&& |; )uv sync", line)]
        assert commands == [], name


def test_only_a_worktree_s_build_waits_behind_the_gate() -> None:
    build = (REPO / "Taskfile.yml").read_text(encoding="utf-8").split("\n  build:\n")[1].split("\n  dev:frontend:\n")[0]
    assert '[ -f .git ] && [ -f .tooling/runners/heavy_run.py ]' in build
