"""The search of the tier folders for the one served file at a path below a tier folder."""

from __future__ import annotations

import logging
from pathlib import Path

from backend.page_url.moved_page import MovedPage
from backend.page_url.tier_folder_search import search_tier_folders

_GROUPS = ("tiers", "projects")
_PAGE = MovedPage("a", "research/page.html")


def _write(folder: Path, path: str) -> Path:
    file = folder / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("x")
    return file


def _search(folder: Path, page: MovedPage = _PAGE, limit_sec: float = 5.0) -> str | None:
    return search_tier_folders(folder, page, _GROUPS, lambda path: (folder / path).resolve(), limit_sec)


def test_the_file_is_found_below_a_tier_at_any_depth(tmp_path):
    _write(tmp_path, "a/tiers/x/projects/y/research/page.html")
    _write(tmp_path, "a/work/research/page.html")  # not below a tier folder
    _write(tmp_path, "b/tiers/x/research/page.html")  # below another root

    assert _search(tmp_path) == "a/tiers/x/projects/y/research/page.html"


def test_without_a_root_every_folder_right_in_the_origin_is_read(tmp_path):
    _write(tmp_path, "b/tiers/x/research/page.html")

    assert _search(tmp_path, MovedPage(None, "research/page.html")) == "b/tiers/x/research/page.html"


def test_two_paths_to_one_file_are_one_file(tmp_path):
    _write(tmp_path, "a/research/page.html")
    (tmp_path / "a/tiers/x/research").mkdir(parents=True)
    (tmp_path / "a/tiers/x/research/page.html").symlink_to(tmp_path / "a/research/page.html")

    assert _search(tmp_path) is not None


def test_a_tier_folder_that_is_a_link_is_not_read(tmp_path):
    _write(tmp_path, "elsewhere/research/page.html")
    (tmp_path / "a/tiers").mkdir(parents=True)
    (tmp_path / "a/tiers/loop").symlink_to(tmp_path / "a")
    (tmp_path / "a/tiers/away").symlink_to(tmp_path / "elsewhere")

    assert _search(tmp_path) is None


def test_nothing_is_said_when_the_time_is_up_before_every_folder_was_read(tmp_path, caplog):
    _write(tmp_path, "a/tiers/x/research/page.html")

    with caplog.at_level(logging.WARNING):
        assert _search(tmp_path, limit_sec=0.0) is None

    assert "gave up" in caplog.text
