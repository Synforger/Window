"""Which repositories a `peer_has_commit` check can be about: the shared list, and the rows of the machine's own list that hold a path under the platform root."""
from __future__ import annotations

from backend._common import paths
from backend.remote_run import machine_repo_list, repo_list

SHARED = '[[repo]]\nname = "tool"\npath = "tools/tool"\n'
OWN = """[[repo]]
name = "own-notes"
path = "notes"
[[repo]]
name = "tool"
path = "elsewhere/tool"
[[repo]]
name = "extras-only"
extras = ["voice"]
[[repo]]
name = "outside"
path = "../outside"
"""


def lists(root, *, shared: str | None, own: str | None) -> None:
    for folder, text in ((root / "manifest", shared), (root / "config" / "platform", own)):
        if text is not None:
            folder.mkdir(parents=True)
            (folder / "repos.toml").write_text(text, encoding="utf-8")


def test_the_own_rows_with_a_path_are_added_and_a_name_on_both_lists_is_the_shared_row(tmp_path, monkeypatch):
    lists(tmp_path, shared=SHARED, own=OWN)
    monkeypatch.setattr(paths, "PLATFORM_ROOT", tmp_path)
    found = {name: row.clone for name, row in machine_repo_list.checkable_repos().items()}
    assert found == {"tool": (tmp_path / "tools/tool").resolve(), "own-notes": (tmp_path / "notes").resolve()}
    assert list(repo_list.known_repos()) == list(repo_list.listed_repos()) == ["tool"]


def test_a_machine_with_no_list_of_its_own_has_the_shared_ones_and_nothing_is_warned(tmp_path, monkeypatch, caplog):
    lists(tmp_path, shared=SHARED, own=None)
    monkeypatch.setattr(paths, "PLATFORM_ROOT", tmp_path)
    assert list(machine_repo_list.checkable_repos()) == ["tool"] and caplog.records == []
    monkeypatch.setattr(paths, "PLATFORM_ROOT", None)
    assert machine_repo_list.checkable_repos() == {}
