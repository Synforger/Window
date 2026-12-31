"""Bring the Python environment in line with uv.lock, without taking anything out of one that another checkout runs from.

  python3 scripts/ci/sync_env.py [<uv sync option>...]

Run by the Taskfile (`setup`, `install:backend`) and by tests/e2e/scripts/heavy-run.sh in place of a bare `uv sync`, with
the system's python3 (it needs no installed package). `uv sync` removes every package its command line does not name, so
where the environment is (`UV_PROJECT_ENVIRONMENT`, else `.venv`, links followed) decides what is run:

- inside this checkout: `uv sync`, as it is
- outside, from the repository's own clone (the one a service runs from): `uv sync --inexact`, which leaves the packages
  of an extra (`voice-call`) in place
- outside, from a linked worktree: refused before uv starts, since a branch's lockfile would change the versions a running
  service uses

Exit code: uv's own, or 2 when it is refused.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ENVIRONMENT_VARIABLE = "UV_PROJECT_ENVIRONMENT"
DEFAULT_ENVIRONMENT = ".venv"
EXIT_REFUSED = 2


def sync_command(environment: Path, root: Path, is_worktree: bool, options: list[str]) -> list[str] | None:
    """The uv command for the checkout at `root`; None when `environment` is one a worktree must leave alone."""
    command = ["uv", "sync", *options]
    if environment.is_relative_to(root):
        return command
    return None if is_worktree else [*command, "--inexact"]


def main(options: list[str]) -> int:
    """Run the sync that fits this checkout, or say why none is run."""
    root = Path(__file__).resolve().parents[2]
    # uv reads a relative path from the project's root
    environment = (root / (os.environ.get(ENVIRONMENT_VARIABLE) or DEFAULT_ENVIRONMENT)).resolve()
    # git keeps a folder at .git in a clone and a file in a linked worktree
    command = sync_command(environment, root, (root / ".git").is_file(), options)
    if command is None:
        print(f"sync_env: refused: the environment {environment} is outside this worktree, and a sync from here would change the "
              f"packages of whatever runs from it. Unset {ENVIRONMENT_VARIABLE} (or remove the {DEFAULT_ENVIRONMENT} link) and this "
              f"worktree gets an environment of its own: env -u {ENVIRONMENT_VARIABLE} <command>", file=sys.stderr)
        return EXIT_REFUSED
    return subprocess.run(command, cwd=root, check=False).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
