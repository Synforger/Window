"""The list of this machine's books as it is sent to a screen that may hold an earlier picture of it. Every answer carries the mark
`picture`. A read that names a mark still kept here (`since`), of the same books, gets for each book only the rows that changed or
were added (`items`), the ids of those that left it (`gone`) and, when laying these over the rows it holds would not give the order
of the whole list, that order (`order`); the answer repeats `since`. Every other read gets every row. Of a picture only the
fingerprint of each row is kept, never the row: of its values as `marshal` writes them, which tells them apart by type too and
costs half of writing its JSON, so that only what is sent is written as JSON. Used by `routes/deck_operator.py`.
"""
from __future__ import annotations

import hashlib
import json
import marshal
import secrets
import threading
from collections import OrderedDict
from typing import Any

#: How many pictures are kept: several devices read the list, each holding its own; the one unused longest leaves first.
PICTURES_KEPT = 16
#: The length of the fingerprint of a row: 128 bits, so that two texts of a row do not meet.
_PRINT_BYTES = 16
_MARK_BYTES = 9
#: From version 3 on, `marshal` notes which strings are interned and points back at an object it has written, so that equal rows
#: put together apart would differ in their bytes; version 2 writes the values alone.
_MARSHAL_VERSION = 2

#: By book name, in the order of the answer: row id → fingerprint, in the order of the rows.
Picture = dict[str, dict[int, bytes]]


class ListPictures:
    """The pictures of the list the screens were given, by mark."""

    def __init__(self) -> None:
        self._kept: OrderedDict[str, Picture] = OrderedDict()
        self._guard = threading.Lock()

    def written(self, answer: dict[str, Any], since: str | None) -> bytes:
        """The JSON of `answer`, a whole list; only what differs from the picture `since` when that one is kept and of the same
        books. `answer` is not changed."""
        with self._guard:
            held = self._kept.get(since) if since else None
        if held is not None and list(held) != [book["name"] for book in answer["books"]]:
            held = None
        picture = {book["name"]: {row["id"]: _fingerprint(row) for row in book["items"]} for book in answer["books"]}
        mark = self._keep(picture)
        if held is None:
            return _encoded({**answer, "picture": mark})
        books = [_difference(book, picture[book["name"]], held[book["name"]]) for book in answer["books"]]
        return _encoded({**answer, "books": books, "picture": mark, "since": since})

    def _keep(self, picture: Picture) -> str:
        """The mark of `picture`: that of the same one when it is kept already, so that reads of a book at rest fill no places."""
        with self._guard:
            mark = next((mark for mark, kept in self._kept.items() if _is_same(kept, picture)), None) or secrets.token_urlsafe(_MARK_BYTES)
            self._kept[mark] = picture
            self._kept.move_to_end(mark)
            while len(self._kept) > PICTURES_KEPT:
                self._kept.popitem(last=False)
            return mark


def _is_same(one: Picture, other: Picture) -> bool:
    """Whether two pictures hold the same rows in the same order."""
    return one == other and list(one) == list(other) and all(list(one[name]) == list(rows) for name, rows in other.items())


def _difference(book: dict[str, Any], prints: dict[int, bytes], held: dict[int, bytes]) -> dict[str, Any]:
    """The book of the answer with what differs from the prints `held` in place of its rows."""
    changed = [row for row in book["items"] if held.get(row["id"]) != prints[row["id"]]]
    told: dict[str, Any] = {"gone": [number for number in held if number not in prints]}
    laid = [*(number for number in held if number in prints), *(number for number in prints if number not in held)]
    if laid != list(prints):
        told["order"] = list(prints)
    return {**book, **told, "items": changed}


def _encoded(value: Any) -> bytes:
    """`value` as `JSONResponse` writes it."""
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _fingerprint(row: dict[str, Any]) -> bytes:
    try:
        written = marshal.dumps(row, _MARSHAL_VERSION)
    except ValueError:      # a value of a type `marshal` does not write (a subclass of `str`): its JSON tells it apart
        written = _encoded(row)
    return hashlib.blake2b(written, digest_size=_PRINT_BYTES).digest()
