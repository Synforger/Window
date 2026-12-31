"""The page port sends the old URL of a page to where the page is now, after the tier folders were renamed.

The requests go through the app the backend serves (`assembled_page_app`), with folders renamed on disk between the
URL being made and being opened.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.tests.routes.test_files_routes import _page_client, _with_page_origin

_TAB = "ses_0123456789ab"
_FOLDERS = ["*/pages", "*/tiers/**/pages", "*/projects/**/pages", "*/tiers/**/research"]
#: What a browser says of a request that opens a page (= a followed link, a URL typed or tapped).
_OPENING = {"Sec-Fetch-Dest": "document"}


@pytest.fixture
def served(tmp_path, monkeypatch):
    """(client, the page origin's folder)."""
    origin = tmp_path / "origin"
    origin.mkdir()
    client, _ = _page_client(tmp_path, monkeypatch, origin)
    _with_page_origin(monkeypatch, origin, folders=_FOLDERS)
    return client, origin


def _write(origin: Path, path: str, text: str = "<p>page</p>") -> Path:
    file = origin / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    return file


def _get(client, path: str, headers: dict[str, str] = _OPENING):
    return client.get("/" + path, follow_redirects=False, headers=headers)


@pytest.mark.parametrize("old, new", [
    (f"a/projects/old/subprojects/sub/pages/{_TAB}/index.html", f"a/tiers/new/tiers/sub/pages/{_TAB}/index.html"),
    (f"a/tiers/old/pages/{_TAB}/branch/report.html", f"a/tiers/group/tiers/old/pages/{_TAB}/branch/report.html"),
    (f"a/tiers/old/pages/{_TAB}/index.html", f"b/tiers/new/pages/{_TAB}/index.html"),
])
def test_the_old_url_of_a_tab_page_opens_the_page_where_it_is_now(served, old, new):
    client, origin = served
    _write(origin, old, "<p>the page</p>")
    assert _get(client, old).status_code == 200
    (origin / new).parent.mkdir(parents=True)
    (origin / old).rename(origin / new)

    moved = _get(client, old + "?view=all&q=a%20b")

    assert moved.status_code == 302
    assert moved.headers["location"] == f"/{new}?view=all&q=a%20b"
    assert client.get("/" + old, headers=_OPENING).text == "<p>the page</p>"


@pytest.mark.parametrize("old, new", [
    ("a/tiers/old/research/x/page.html", "a/tiers/new/research/x/page.html"),
    ("a/tiers/old/research/page.html", "a/tiers/group/tiers/old/research/page.html"),
    ("a/projects/old/pages/index.html", "a/tiers/old/pages/index.html"),
])
def test_the_old_url_of_a_page_of_a_renamed_tier_opens_the_page_where_it_is_now(served, old, new):
    client, origin = served
    (origin / new).parent.mkdir(parents=True)
    _write(origin, new)

    moved = _get(client, old)

    assert (moved.status_code, moved.headers.get("location")) == (302, f"/{new}")


def test_a_path_with_letters_outside_ascii_is_sent_in_percent_form(served):
    client, origin = served
    _write(origin, f"a/tiers/新しい段/pages/{_TAB}/index.html")

    moved = _get(client, f"a/tiers/前の段/pages/{_TAB}/index.html")

    assert moved.headers["location"] == f"/a/tiers/%E6%96%B0%E3%81%97%E3%81%84%E6%AE%B5/pages/{_TAB}/index.html"


@pytest.mark.parametrize("old, twins", [
    (f"a/tiers/old/pages/{_TAB}/index.html", [f"a/tiers/x/pages/{_TAB}/index.html",
                                              f"b/tiers/y/pages/{_TAB}/index.html"]),
    ("a/tiers/old/research/page.html", ["a/tiers/x/research/page.html", "a/tiers/y/research/page.html"]),
])
def test_two_files_that_could_be_the_page_are_not_chosen_between(served, old, twins):
    client, origin = served
    for twin in twins:
        _write(origin, twin)
    _write(origin, "a/research/unused.html")

    assert _get(client, old).status_code == 404


@pytest.mark.parametrize("old, hidden", [
    (f"a/tiers/old/pages/{_TAB}/index.html", f"a/tiers/_archive/pages/{_TAB}/index.html"),
    ("a/tiers/old/pages/notes.html", "a/pages_private/notes.html"),
    ("a/tiers/old/research/page.html", "a/research/page.html"),
])
def test_a_file_in_a_folder_that_is_not_served_is_not_told_of(served, old, hidden):
    # `a/research` is not listed in `_FOLDERS` (only the research folders of tiers are)
    client, origin = served
    nothing = _get(client, old)
    _write(origin, hidden)

    answer = _get(client, old)

    assert (answer.status_code, answer.content) == (nothing.status_code, nothing.content) == (404, nothing.content)
    assert "location" not in answer.headers


def test_a_file_that_is_not_served_does_not_count_as_a_second_one(served):
    client, origin = served
    _write(origin, "a/research/page.html")
    _write(origin, "a/tiers/new/research/page.html")

    assert _get(client, "a/tiers/old/research/page.html").headers["location"] == "/a/tiers/new/research/page.html"


def test_a_page_of_a_tier_is_not_looked_for_in_the_folder_of_another_agent(served):
    client, origin = served
    _write(origin, "b/tiers/new/research/page.html")

    assert _get(client, "a/tiers/old/research/page.html").status_code == 404


def test_a_link_that_leads_out_of_the_folder_is_not_followed(served, tmp_path):
    client, origin = served
    outside = _write(tmp_path, "outside/page.html")
    link = origin / f"a/tiers/new/pages/{_TAB}/index.html"
    link.parent.mkdir(parents=True)
    link.symlink_to(outside)

    assert _get(client, f"a/tiers/old/pages/{_TAB}/index.html").status_code == 404


def test_a_path_that_leads_out_of_the_folder_is_refused_as_before(served, tmp_path):
    client, origin = served
    _write(origin, f"a/tiers/new/pages/{_TAB}/index.html")

    answer = _get(client, f"%2e%2e/a/tiers/old/pages/{_TAB}/index.html")

    assert answer.status_code == 403


def test_a_path_outside_the_listed_folders_is_refused_as_before(served):
    client, origin = served
    _write(origin, "a/tiers/new/research/page.html")

    assert _get(client, "a/projects/old/research/page.html").status_code == 403


def test_the_page_store_and_other_methods_are_not_sent_on(served):
    client, origin = served
    _write(origin, f"a/tiers/new/pages/{_TAB}/index.html")
    old = f"a/tiers/old/pages/{_TAB}/index.html"

    assert _get(client, ".store/" + old).status_code == 404
    put = client.put("/.store/" + old, json={"a": 1}, follow_redirects=False)
    assert put.status_code == 404
    for method in ("POST", "PUT", "DELETE"):
        assert client.request(method, "/" + old, follow_redirects=False).status_code == 405


@pytest.mark.parametrize("dest", ["iframe", "frame"])
def test_a_page_opened_inside_a_frame_is_sent_on_too(served, dest):
    client, origin = served
    _write(origin, f"a/tiers/new/pages/{_TAB}/index.html")

    assert _get(client, f"a/tiers/old/pages/{_TAB}/index.html", {"Sec-Fetch-Dest": dest}).status_code == 302


@pytest.mark.parametrize("headers", [{"Sec-Fetch-Dest": "empty"}, {"Sec-Fetch-Dest": "image"}, {}])
def test_what_a_page_reads_itself_is_not_sent_on(served, headers):
    # a browser ignores the paths of `connect-src` after a redirect, so a page that was sent on could read the page of a
    # neighbouring folder by asking for it below its own
    client, origin = served
    _write(origin, f"a/tiers/y/pages/{_TAB}/other.html")

    answer = _get(client, f"a/tiers/x/pages/ses_111111111111/pages/{_TAB}/other.html", headers)

    assert answer.status_code == 404
    assert "location" not in answer.headers
