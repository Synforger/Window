"""What crosses to the other machine: never `ide_window`, and every other byte as it was."""
import json

from backend.peer_tabs.request_rewrite import (
    carried_request_headers,
    file_query,
    form_without_local_fields,
    json_without_local_fields,
)

FILE_BYTES = b"\x89PNG\r\n\x1a\n\x00ide_window\r\n--not-the-boundary\r\n\r\n\xff"


def _part(disposition: str, content: bytes) -> bytes:
    return b"--B\r\nContent-Disposition: " + disposition.encode() + b"\r\n\r\n" + content + b"\r\n"


def test_json_loses_the_window_and_keeps_the_rest():
    body = json.dumps({"text": "こんにちは", "enter": True, "ide_window": "w1"}).encode()
    assert json.loads(json_without_local_fields(body)) == {"text": "こんにちは", "enter": True}
    untouched = b'{"text": "a",  "enter": true}'
    assert json_without_local_fields(untouched) == untouched
    assert json_without_local_fields(b"{not json") is None


def test_a_form_loses_the_window_and_its_files_stay_byte_for_byte():
    text = _part('form-data; name="text"', b"hello")
    window = _part('form-data; name="ide_window"', b"w1")
    unquoted = _part("form-data; name=ide_window", b"w2")
    file = _part('form-data; name="files"; filename="a.png"', FILE_BYTES)
    body = text + window + file + unquoted + b"--B--\r\n"
    cleaned = form_without_local_fields("multipart/form-data; boundary=B", body)
    assert cleaned == text + file + b"--B--\r\n"


def test_a_form_without_files_is_cleaned_too():
    cleaned = form_without_local_fields("application/x-www-form-urlencoded", b"text=a+b&ide_window=w1")
    assert cleaned == b"text=a+b"


def test_a_form_that_cannot_be_read_does_not_cross():
    assert form_without_local_fields("multipart/form-data", b"x") is None
    assert form_without_local_fields("multipart/form-data; boundary=B", b"no delimiter at all") is None
    assert form_without_local_fields("text/plain", b"ide_window=w1") is None


def test_who_the_screen_is_does_not_cross():
    headers = [(name.encode(), b"v") for name in (
        "content-type", "idempotency-key", "origin", "referer", "cookie", "authorization", "sec-fetch-site",
        "x-forwarded-for", "x-forwarded-host", "host", "content-length", "accept-encoding", "x-cpc-program")]
    assert [name for name, _ in carried_request_headers(headers)] == ["content-type", "idempotency-key"]


def test_a_files_query_carries_the_path_and_the_tab_only():
    assert file_query("path=%2Fa&ide_window=w&session_id=other&path=%2Fb%20c", "ses_1") == "path=%2Fb+c&session_id=ses_1"
