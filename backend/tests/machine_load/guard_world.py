"""A guard of the tests for the hiding of the heavy bundles: the boundaries by folder, the boundaries each
conversation has read, and the outward names, behind the three questions `tabs list` asks the guard (`peers.py
--covers`, `--shown-folders` and `--roles`). `backend/cli/guard_questions.py` is pointed at it, so no test reads the
machine's own guard.

The fake guard: a conversation knows a boundary when it has read it; it covers another conversation when it has read
every boundary that one has read; it may be shown a folder that lies in no boundary it has not read.
"""
from __future__ import annotations

import json
from pathlib import Path

import backend.cli.guard_questions as guard_questions
import backend.cli.hidden_tabs as hidden_tabs

FAKE_PEERS = '''
import json
import sys
from pathlib import Path

here = Path(__file__).parent
args = sys.argv[1:]


def read(session):
    path = here / "marks" / f"{session}.json"
    return set(json.loads(path.read_text(encoding="utf-8"))["areas"]) if path.is_file() else set()


if "--shown-folders" in args:
    areas = json.loads((here / "areas.json").read_text(encoding="utf-8"))
    unread = [Path(root) for name, root in areas.items() if name not in read(args[args.index("--to") + 1])]
    for line in sys.stdin.read().splitlines():
        if not any(root == Path(line) or root in Path(line).parents for root in unread):
            print(line)
    sys.exit(0)
if "--covers" in args:
    sys.exit(0 if read(args[args.index("--covers") + 1]) <= read(args[args.index("--to") + 1]) else 1)
if "--roles" in args:
    for name, folder in json.loads((here / "roles.json").read_text(encoding="utf-8")).items():
        print(f"{name}\\t{folder}")
    sys.exit(0)
sys.exit(2)
'''

class GuardWorld:
    """The fake guard under `folder`, which the client asks while the test runs."""

    def __init__(self, folder: Path, monkeypatch) -> None:
        self.hooks = folder / "home/.git-hooks/agent-hooks/claude-code"
        (self.hooks / "marks").mkdir(parents=True)
        (self.hooks / "peers.py").write_text(FAKE_PEERS, encoding="utf-8")
        self.areas: dict[str, str] = {}
        self.roles: dict[str, str] = {}
        self._save()
        monkeypatch.setattr(guard_questions, "PEERS", self.hooks / "peers.py")
        monkeypatch.setattr(hidden_tabs, "MARKS", self.hooks / "marks")

    def boundary(self, name: str, folder: Path) -> Path:
        """Make `folder` (created) the boundary `name`."""
        folder.mkdir(parents=True, exist_ok=True)
        self.areas[name] = str(folder.resolve())
        self._save()
        return folder

    def read(self, conversation: str, *areas: str) -> None:
        """Mark the conversation as having read inside `areas`."""
        (self.hooks / "marks" / f"{conversation}.json").write_text(json.dumps({"areas": list(areas)}), encoding="utf-8")

    def outward(self, name: str, folder: Path) -> None:
        """Let the guard show the folder of a boundary by `name`."""
        self.roles[name] = str(folder)
        self._save()

    def _save(self) -> None:
        (self.hooks / "areas.json").write_text(json.dumps(self.areas), encoding="utf-8")
        (self.hooks / "roles.json").write_text(json.dumps(self.roles), encoding="utf-8")
