"""`Sight` (`backend/cli/hidden_tabs.py`), the judgement `tabs list`, `tabs capacity` and the load watch share: it asks
the guard once per conversation, several at once, and about all the folders of a look in one question. The guard's
command is replaced and counted, or is a made-up one under a made-up HOME, so no test calls the real guard."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import backend.cli.guard_questions as guard_questions
import backend.cli.hidden_tabs as hidden_tabs
from backend.cli.hidden_tabs import GUARD_ASKS_MAX, NOBODY, Place, Sight


class FakeGuard:
    """Counts the guard's `--covers` commands (and how many ran at once), answered by the exit code set per
    conversation (0 = covered), and its `--shown-folders` questions, answered by leaving out the folders in `bounded`."""

    def __init__(self, monkeypatch, tmp_path: Path) -> None:
        peers = tmp_path / "peers.py"
        peers.write_text("", encoding="utf-8")
        monkeypatch.setattr(guard_questions, "PEERS", peers)
        monkeypatch.setattr(guard_questions.subprocess, "run", self._run)
        self.asked: list[str] = []
        self.folder_questions: list[tuple[str, list[str]]] = []
        self.bounded: list[Path] = []
        self.exit_codes: dict[str, int] = {}
        self.peak = 0
        self._running = 0
        self._lock = threading.Lock()
        self._overlap = threading.Event()

    def _run(self, command: list[str], **options: object) -> subprocess.CompletedProcess:
        if "--shown-folders" in command:
            folders = options["input"].decode("utf-8").splitlines()
            self.folder_questions.append((command[command.index("--to") + 1], folders))
            shown = [folder for folder in folders
                     if not any(root.resolve() in (Path(folder), *Path(folder).parents) for root in self.bounded)]
            return subprocess.CompletedProcess(command, 0, "".join(f"{folder}\n" for folder in shown).encode("utf-8"))
        conversation = command[command.index("--covers") + 1]
        with self._lock:
            self.asked.append(conversation)
            self._running += 1
            self.peak = max(self.peak, self._running)
        self._overlap.wait(0.05)
        with self._lock:
            self._running -= 1
        return subprocess.CompletedProcess(command, self.exit_codes.get(conversation, 0))


@pytest.fixture
def guard(monkeypatch, tmp_path) -> FakeGuard:
    return FakeGuard(monkeypatch, tmp_path)


@pytest.fixture
def secret(guard, tmp_path) -> Path:
    """The boundary `secret` at `tmp_path/secret`, with a folder `work` in it."""
    (tmp_path / "secret/work").mkdir(parents=True)
    guard.bounded.append(tmp_path / "secret")
    return tmp_path / "secret"


def test_the_same_conversation_asked_twice_is_asked_of_the_guard_once(guard):
    sight = Sight("viewer")
    assert sight.known("other") is True and sight.known("other") is True
    assert guard.asked == ["other"]


def test_known_after_prefetch_does_not_ask_the_guard(guard):
    guard.exit_codes["b"] = 1
    sight = Sight("viewer")
    sight.prefetch(["a", "b", "a"])
    assert sorted(guard.asked) == ["a", "b"]
    assert (sight.known("a"), sight.known("b")) == (True, False)
    sight.prefetch(["a", "b"])
    assert sorted(guard.asked) == ["a", "b"]


def test_prefetch_asks_several_at_once_but_not_more_than_the_limit(guard):
    Sight("viewer").prefetch([f"c{number}" for number in range(GUARD_ASKS_MAX * 3)])
    assert 1 < guard.peak <= GUARD_ASKS_MAX


@pytest.mark.parametrize("failure", ["missing", "nonzero", "timeout", "cannot-run"])
def test_a_guard_that_cannot_answer_hides_the_tab_as_before(guard, monkeypatch, failure):
    if failure == "missing":
        monkeypatch.setattr(guard_questions, "PEERS", Path("/nonexistent/peers.py"))
    elif failure == "nonzero":
        guard.exit_codes["other"] = 3
    else:
        error = subprocess.TimeoutExpired("peers", 1) if failure == "timeout" else OSError("no such command")

        def fail(*_: object, **__: object) -> None:
            raise error
        monkeypatch.setattr(guard_questions.subprocess, "run", fail)
    sight = Sight("viewer")
    sight.prefetch(["other"])
    assert sight.known("other") is False
    assert sight.is_seen(Place("tiers/x", None, "other", 1), is_self=False) is False


def test_a_viewer_without_a_session_asks_the_guard_nothing(guard):
    sight = Sight(None)
    assert sight.known("other") is False
    assert guard.asked == []


def test_the_same_folder_is_asked_of_the_guard_once_however_often_works_unknown_is_asked(guard, secret, tmp_path):
    sight = Sight("viewer")
    assert [sight.works_unknown(secret / "work") for _ in range(5)] == [True] * 5
    assert sight.works_unknown(tmp_path) is False
    assert sight.works_unknown(None) is False
    assert len(guard.folder_questions) == 2


def test_the_folders_of_a_look_are_asked_in_one_question(guard, secret, tmp_path):
    sight = Sight("viewer")
    sight.prefetch_folders([secret / "work", tmp_path, str(tmp_path), None])
    assert (sight.works_unknown(secret / "work"), sight.works_unknown(tmp_path)) == (True, False)
    sight.prefetch_folders([tmp_path])
    real = tmp_path.resolve()
    assert guard.folder_questions == [("viewer", [str(real / "secret/work"), str(real)])]


def test_a_reader_that_has_read_no_boundary_is_asked_about_by_an_empty_session(guard, tmp_path):
    assert Sight(NOBODY).works_unknown(tmp_path) is False
    assert [viewer for viewer, _ in guard.folder_questions] == [""]


def test_a_question_about_folders_that_fails_hides_and_is_not_asked_again(guard, monkeypatch, tmp_path):
    attempts: list[int] = []

    def broken(*_: object, **__: object) -> None:
        attempts.append(1)
        raise OSError("no guard")
    monkeypatch.setattr(guard_questions.subprocess, "run", broken)
    sight = Sight("viewer")
    assert sight.works_unknown(tmp_path) is True and sight.works_unknown(tmp_path) is True
    assert len(attempts) == 1


def test_a_viewer_without_a_session_hides_every_folder_without_asking_the_guard(guard, tmp_path):
    sight = Sight(None)
    sight.prefetch_folders([tmp_path])
    assert sight.works_unknown(tmp_path) is True
    assert guard.folder_questions == []


def test_another_sight_shares_no_memo(guard, tmp_path):
    first, second = Sight("viewer"), Sight("viewer")
    first.known("other")
    first.works_unknown(tmp_path)
    second.known("other")
    second.works_unknown(tmp_path)
    assert guard.asked == ["other", "other"]
    assert len(guard.folder_questions) == 2


def test_the_functions_of_the_module_answer_through_a_new_sight_each_time(guard, secret, tmp_path):
    place = Place("tiers/x", tmp_path, "other", 1)
    assert hidden_tabs.known_to("viewer", "other") is True
    assert hidden_tabs.is_seen(place, is_self=False, mine="viewer") is True
    assert hidden_tabs.works_unknown("viewer", secret / "work") is True
    assert guard.asked == ["other"] * 2
    assert len(guard.folder_questions) == 2


def test_only_a_tab_that_is_not_the_viewer_and_has_read_a_boundary_asks_the_guard(guard, tmp_path):
    sight = Sight("viewer")
    assert sight.asks_guard(Place("tiers/x", tmp_path, "c", 2), is_self=False) is True
    assert sight.asks_guard(Place("tiers/x", tmp_path, "c", 2), is_self=True) is False
    assert sight.asks_guard(Place("tiers/x", tmp_path, "c", 0), is_self=False) is False
    assert sight.asks_guard(Place(None, tmp_path, "c", 2), is_self=False) is False


def test_a_tab_in_a_boundary_the_viewer_does_not_know_is_hidden_without_asking_what_it_has_read(guard, secret):
    sight = Sight("viewer")
    place = Place("tiers/x", secret / "work", "other", 2)
    assert sight.asks_guard(place, is_self=False) is False
    assert sight.is_seen(place, is_self=False) is False
    assert guard.asked == []


#: A guard with its answer to the question of the folders, by how it is broken (`healthy` shows every folder asked;
#: `missing` has no file). The boundary table a guard keeps beside it holds no boundary here: a client that read the
#: table instead of asking would show the tab.
FOLDER_GUARDS = {
    "healthy": "import sys\nsys.stdout.write(sys.stdin.read())\n",
    "missing": None,
    "old": "import sys\nsys.exit(2)\n",
    "slow": "import time\ntime.sleep(5)\n",
    "broken": "import sys\nsys.stdout.write(sys.stdin.read() + 'warning: something\\n')\n",
}
EMPTY_TABLE = "def load_areas():\n    return {}\n\n\ndef unknown_areas(read, areas):\n    return []\n"
#: Judges one tab in a process of its own, so that the guard is the one under its HOME; argv: folder, the seconds a
#: question may take (empty: the client's own limit)
JUDGE_ONE_TAB = """
import subprocess, sys
from pathlib import Path
real = subprocess.run
def run(command, **options):
    if sys.argv[2]:
        options["timeout"] = float(sys.argv[2])
    return real(command, **options)
subprocess.run = run
from backend.cli.hidden_tabs import Place, Sight
print(Sight("viewer").is_seen(Place("tiers/x", Path(sys.argv[1]), "other", 0), is_self=False))
"""


@pytest.mark.parametrize("state", FOLDER_GUARDS)
def test_a_tab_in_a_folder_that_may_be_bounded_is_hidden_unless_the_guard_shows_the_folder(tmp_path, state):
    hooks = tmp_path / "home/.git-hooks"
    (hooks / "agent-hooks/claude-code").mkdir(parents=True)
    (hooks / "scanners").mkdir()
    (hooks / "scanners/corpus-scan.py").write_text(EMPTY_TABLE, encoding="utf-8")
    if FOLDER_GUARDS[state] is not None:
        (hooks / "agent-hooks/claude-code/peers.py").write_text(FOLDER_GUARDS[state], encoding="utf-8")
    done = subprocess.run([sys.executable, "-c", JUDGE_ONE_TAB, str(tmp_path), "1" if state == "slow" else ""],
                          cwd=Path(__file__).resolve().parents[3], env={**os.environ, "HOME": str(tmp_path / "home")},
                          capture_output=True, text=True, check=True)
    assert done.stdout.strip() == str(state == "healthy")
