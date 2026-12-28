"""`GET /file/download` and its check: the original of a file in a handover folder is handed out byte for byte, and no
spelling of a path reaches a file outside such a folder."""
from __future__ import annotations

import unicodedata
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

import backend.routes.file_download as file_download

# Bytes no text or archive reader would leave alone: every value, line ends of both kinds, no line end at the close.
CONTENT = bytes(range(256)) * 300 + b"\r\n\n\x00tail"
SCREEN_SIDE = Path(__file__).resolve().parents[3] / "frontend/src/features/file-preview/useFileDownload.js"


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = (tmp_path / "home").resolve()
    root.mkdir()
    monkeypatch.setattr(file_download, "HOME", root)
    return root


@pytest.fixture
def handover(home):
    folder = home / "agent" / "tiers" / "a" / file_download.HANDOVER_FOLDER
    folder.mkdir(parents=True)
    return folder


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(file_download.router)
    return TestClient(app)


def ask(client, path):
    """(whether the check offers the path, the answer of the download)."""
    check = client.get("/file/download/check", params={"path": str(path)})
    assert check.status_code == 200
    return check.json()["savable"], client.get("/file/download", params={"path": str(path)})


@pytest.mark.parametrize("name", ["deck.pptx", "table.xlsx", "letter.docx", "spec.pdf", "delivery.zip", "見積もり 1.pptx"])
def test_the_original_is_handed_out_byte_for_byte_under_its_name(client, handover, name):
    (handover / name).write_bytes(CONTENT)
    savable, answer = ask(client, handover / name)
    assert savable is True
    assert answer.status_code == 200
    assert answer.content == CONTENT
    disposition = answer.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert name in disposition or quote(name) in disposition


def test_a_file_in_a_folder_below_the_handover_folder_is_handed_out(client, handover):
    (handover / "12-29").mkdir()
    (handover / "12-29" / "a.zip").write_bytes(CONTENT)
    savable, answer = ask(client, handover / "12-29" / "a.zip")
    assert savable is True and answer.content == CONTENT


def test_the_folder_name_is_read_in_any_unicode_form(client, home, monkeypatch):
    monkeypatch.setattr(file_download, "HANDOVER_FOLDER", "ガ")
    folder = home / unicodedata.normalize("NFD", "ガ")
    folder.mkdir()
    (folder / "a.zip").write_bytes(CONTENT)
    assert ask(client, folder / "a.zip")[0] is True


def _outside(home, handover):
    """Every way to name a file that is not in a handover folder, by what it tries."""
    secret = home / "agent" / "plan.pdf"
    secret.write_bytes(CONTENT)
    beyond = home.parent / file_download.HANDOVER_FOLDER
    beyond.mkdir()
    (beyond / "a.pdf").write_bytes(CONTENT)
    (handover / "link.pdf").symlink_to(secret)
    (handover / "folder").symlink_to(home / "agent")
    (home / "agent" / "named").mkdir()
    (home / "agent" / "named" / "a.pdf").write_bytes(CONTENT)
    (home / "x").mkdir()
    (home / "x" / file_download.HANDOVER_FOLDER).symlink_to(home / "agent" / "named")
    similar = home / f"{file_download.HANDOVER_FOLDER}_old"
    similar.mkdir()
    (similar / "a.pdf").write_bytes(CONTENT)
    (home / "agent" / f"{file_download.HANDOVER_FOLDER}.pdf").write_bytes(CONTENT)
    (handover / ".env").write_bytes(CONTENT)
    (handover / "server.pem").write_bytes(CONTENT)
    return {
        "a file elsewhere": secret,
        "dots out of the folder": f"{handover}/../../../plan.pdf",
        "a link in the folder to a file outside": handover / "link.pdf",
        "a link in the folder to a folder outside": handover / "folder" / "plan.pdf",
        "a link with the folder's name": home / "x" / file_download.HANDOVER_FOLDER / "a.pdf",
        "a folder of that name outside home": beyond / "a.pdf",
        "a folder whose name only starts so": similar / "a.pdf",
        "a file with the folder's name": home / "agent" / f"{file_download.HANDOVER_FOLDER}.pdf",
        "a secret file in the folder": handover / ".env",
        "a key in the folder": handover / "server.pem",
        "the folder itself": handover,
        "a file that is not there": handover / "none.zip",
        "a zero byte": f"{handover}/a\0.zip",
        "nothing": "",
    }


def test_no_spelling_reaches_a_file_outside_a_handover_folder(client, home, handover):
    for what, path in _outside(home, handover).items():
        savable, answer = ask(client, path)
        assert savable is False, what
        assert answer.status_code == 403, what
        assert CONTENT not in answer.content, what


def test_a_link_from_outside_into_the_folder_is_judged_by_where_it_leads(client, home, handover):
    (handover / "a.zip").write_bytes(CONTENT)
    (home / "short.zip").symlink_to(handover / "a.zip")
    savable, answer = ask(client, home / "short.zip")
    assert savable is True and answer.content == CONTENT


def test_a_file_over_the_limit_is_refused_with_the_limit(client, handover, monkeypatch):
    monkeypatch.setattr(file_download, "DOWNLOAD_LIMIT_MB", 1)
    (handover / "fits.zip").write_bytes(b"0" * 1024 * 1024)
    (handover / "over.zip").write_bytes(b"0" * (1024 * 1024 + 1))
    assert ask(client, handover / "fits.zip")[0] is True
    for door in ("/file/download/check", "/file/download"):
        answer = client.get(door, params={"path": str(handover / "over.zip")})
        assert answer.status_code == 413
        assert answer.json()["detail"]["code"] == "file_too_large"
        assert answer.json()["detail"]["params"] == {"limit": "1MB"}


def test_the_screen_asks_about_the_folder_of_the_same_name():
    assert f"const HANDOVER_FOLDER = '{file_download.HANDOVER_FOLDER}'\n" in SCREEN_SIDE.read_text(encoding="utf-8")
