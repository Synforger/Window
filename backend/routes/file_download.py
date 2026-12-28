"""The original of a file an agent hands to the operator, saved from the preview (= the "save" button).

The preview shows a document as pictures of its pages and cannot show an archive at all, so the file itself is handed out
here, byte for byte, as a download. Only a file inside a folder named `HANDOVER_FOLDER` is handed out: the path is resolved
first, so a link or a `..` that leads out of such a folder is judged by where it really leads. The home folder and the
secret paths bound it as they bound `/file`.

The browser that saves the file is another one than the screen's (= Safari on an iPhone), so a refusal there could not be
shown on the screen. The screen asks `/file/download/check` beforehand and offers the button by its answer.
"""
import unicodedata
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from backend._common.config import HOME
from backend._common.errors import raise_error
from backend._internal.path_rules import is_denied

router = APIRouter()

# The name of the folders an agent puts files for the operator into. One may stand anywhere under the home folder.
HANDOVER_FOLDER = "渡す物"
# An archive of a delivery is larger than a page the preview draws. The file is streamed, so its size costs no memory.
DOWNLOAD_LIMIT_MB = 500


def handover_file(written: str) -> Path | None:
    """The file `written` really names, when it is inside a handover folder and may be read. None for any other path."""
    try:
        found = Path(written).expanduser().resolve()
        folders = found.relative_to(HOME).parent.parts
        is_file = found.is_file()
    except (OSError, ValueError, RuntimeError):
        return None
    # A file system may hold a name in another Unicode form than the one written here.
    if HANDOVER_FOLDER not in (unicodedata.normalize("NFC", name) for name in folders):
        return None
    return found if is_file and not is_denied(found) else None


def _refuse_too_large(found: Path) -> None:
    if found.stat().st_size > DOWNLOAD_LIMIT_MB * 1024 * 1024:
        limit = f"{DOWNLOAD_LIMIT_MB}MB"
        raise_error(413, "file_too_large", f"ファイルが大きすぎます（上限 {limit}）", limit=limit)


@router.get("/file/download/check")
def check_download(path: str = Query(...)) -> dict:
    """Whether `/file/download` hands out this path. 413 with the limit for a file that is only too large."""
    found = handover_file(path)
    if found is None:
        return {"savable": False}
    _refuse_too_large(found)
    return {"savable": True}


@router.get("/file/download")
def download_file(path: str = Query(...)) -> FileResponse:
    """The file as it is on the disk, under its own name."""
    found = handover_file(path)
    if found is None:
        raise HTTPException(status_code=403, detail="Access denied")
    _refuse_too_large(found)
    return FileResponse(
        found,
        media_type="application/octet-stream",
        filename=found.name,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )
