"""What `moved_page` keeps of the path of a page that is gone."""

from __future__ import annotations

import pytest

from backend.page_url.moved_page import MovedPage, moved_page

_GROUPS = ("tiers", "projects", "subprojects")
_TAB = "ses_0123456789ab"


@pytest.mark.parametrize("path, expected", [
    (f"a/tiers/x/pages/{_TAB}/index.html", MovedPage(None, f"pages/{_TAB}/index.html")),
    (f"a/projects/x/pages/{_TAB}/branch/y.html", MovedPage(None, f"pages/{_TAB}/branch/y.html")),
    (f"pages/{_TAB}/index.html", MovedPage(None, f"pages/{_TAB}/index.html")),
    ("a/tiers/x/tiers/y/research/z/page.html", MovedPage("a", "research/z/page.html")),
    ("a/projects/x/subprojects/y/pages/index.html", MovedPage("a", "pages/index.html")),
    ("tiers/x/research/page.html", MovedPage("", "research/page.html")),
    ("a/tiers/x/pages/ses_short/index.html", MovedPage("a", "pages/ses_short/index.html")),
])
def test_what_a_rename_of_the_tier_folders_leaves_is_kept(path, expected):
    assert moved_page(path, _GROUPS, "pages") == expected


@pytest.mark.parametrize("path", [
    "a/research/page.html",
    "a/tiers/x/index.html",
    "a/tiers/page.html",
    "a/tiers/x/research/",
    "a/tiers/x/research/../page.html",
    f"../tiers/x/pages/{_TAB}/index.html",
    "",
])
def test_a_path_of_neither_shape_is_not_followed(path):
    assert moved_page(path, _GROUPS, "pages") is None
