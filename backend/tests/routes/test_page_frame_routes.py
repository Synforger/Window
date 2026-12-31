"""What a page of the page port can show in a frame, and what keeps a frame from reaching further than the page does.

A frame of the page's own origin is not apart from the page: the page reads the framed document and runs requests in it,
under the policy of that document. So each way to put a document with a wider policy, or with none, into a frame is shut
here.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.routes import files as files_routes
from backend.tests.routes.test_files_routes import _PAGE_PORT, _page_client, _with_page_origin

_TAB = "ses_0123456789ab"
_PAGE = f"a/tiers/x/pages/{_TAB}/index.html"
_ORIGIN = f"http://testserver:{_PAGE_PORT}"


@pytest.fixture
def served(tmp_path, monkeypatch):
    """(client, the page origin's folder), with a page and a page of a neighbouring folder."""
    origin = tmp_path / "origin"
    for path in (_PAGE, f"a/tiers/x/pages/{_TAB}/branch/report.html", "a/tiers/y/pages/other.html"):
        (origin / path).parent.mkdir(parents=True, exist_ok=True)
        (origin / path).write_text("<p>page</p>")
    client, _ = _page_client(tmp_path, monkeypatch, origin)
    _with_page_origin(monkeypatch, origin, folders=["*/tiers/**/pages"])
    return client, origin


def _directive(response, name: str) -> list[str]:
    """The sources of the directive `name` in the policy of `response`."""
    for directive in response.headers["content-security-policy"].split(";"):
        words = directive.split()
        if words and words[0] == name:
            return words[1:]
    return []


@pytest.mark.parametrize("path, folder", [
    (_PAGE, f"a/tiers/x/pages/{_TAB}/"),
    (f"a/tiers/x/pages/{_TAB}/branch/report.html", f"a/tiers/x/pages/{_TAB}/branch/"),
])
def test_a_page_frames_only_its_own_folder_and_below(served, path, folder):
    client, _ = served

    answer = client.get("/" + path)

    # neither the page store nor the tab's top page, which a page fetches, may be framed
    assert _directive(answer, "frame-src") == [f"{_ORIGIN}/{folder}"]
    # and what answers a frame has to ask the same of its own frames, or the browser does not load it: the server's own
    # answer to a URL too long has no policy, and would be a window with no limit
    assert answer.headers["cross-origin-embedder-policy"] == "require-corp"


def test_a_folder_name_cannot_add_a_source_or_a_directive(served):
    client, origin = served
    page = origin / "a/tiers/x y;z/pages/page.html"
    page.parent.mkdir(parents=True)
    page.write_text("x")

    answer = client.get("/a/tiers/x%20y%3Bz/pages/page.html")

    assert _directive(answer, "frame-src") == [f"{_ORIGIN}/a/tiers/x%20y%3Bz/pages/"]


def test_the_policy_of_the_view_of_the_backend_is_as_it_was(served):
    _, origin = served
    app = FastAPI()
    app.include_router(files_routes.router)

    answer = TestClient(app).get("/file/view" + str(origin / _PAGE))

    assert answer.headers["content-security-policy"] == (
        "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-downloads; "
        "default-src 'none'; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; media-src 'self' data: blob:; font-src 'self' data:; "
        "form-action 'none'; base-uri 'none'; connect-src 'none'; frame-ancestors 'self'"
    )
    assert "cross-origin-embedder-policy" not in answer.headers


@pytest.mark.parametrize("dest, site, status", [
    ("iframe", "same-origin", 404),  # a frame a page of this origin made
    ("frame", "same-origin", 404),
    ("iframe", "cross-site", 404),  # asked for by a sandboxed frame inside such a page
    ("iframe", "same-site", 302),  # the client's own frame, from the backend's port
    ("document", "same-origin", 302),  # a link followed in the window itself
    ("document", "cross-site", 302),
    ("document", "none", 302),
])
def test_a_frame_of_a_page_is_not_sent_on_to_where_a_page_is_now(served, dest, site, status):
    # a browser ignores the paths of `frame-src` after a redirect, so a frame that was sent on could show the page of a
    # neighbouring folder
    client, origin = served
    target = origin / "a/tiers/y/pages/ses_222222222222/moved.html"
    target.parent.mkdir(parents=True)
    target.write_text("x")

    answer = client.get(f"/a/tiers/x/pages/{_TAB}/pages/ses_222222222222/moved.html",
                        headers={"Sec-Fetch-Dest": dest, "Sec-Fetch-Site": site}, follow_redirects=False)

    assert answer.status_code == status


@pytest.mark.parametrize("path", [
    "..%2F..%2F..%2Fy%2Fpages%2Fother.html",
    "branch/..%2F..%2F..%2F..%2Fy%2Fpages%2Fother.html",
    ".%2Findex.html",
    "..%2F..%2F..%2F..%2F..%2F.store%2Fx",
])
def test_an_encoded_slash_does_not_carry_a_path_out_of_the_folder_the_policy_names(served, path):
    # a browser matches `connect-src` and `frame-src` segment by segment, so `..%2F..` is below the folder to it, while
    # the server reads the slashes and would walk up
    client, _ = served

    assert client.get(f"/a/tiers/x/pages/{_TAB}/{path}").status_code == 403


@pytest.mark.parametrize("method, path, status", [
    ("GET", f"a/tiers/x/pages/{_TAB}/missing.html", 404),
    ("GET", "a/secret.html", 403),
    ("GET", f"a/tiers/x/pages/{_TAB}/missing.bin", 415),
    ("GET", f"a/tiers/x/pages/{_TAB}/" + "a" * 400 + ".html", 500),
    ("HEAD", _PAGE, 405),
    ("GET", ".store/" + _PAGE, 200),
])
def test_an_answer_that_is_no_page_is_shut_off_from_the_page_that_framed_it(served, method, path, status):
    # an answer without a policy, in a frame, would give the page a window of its own origin that nothing limits
    client, _ = served
    client = type(client)(client.app, raise_server_exceptions=False)

    answer = client.request(method, "/" + path)

    assert answer.status_code == status
    assert answer.headers["content-security-policy"] == "default-src 'none'; sandbox"
