"""The list of this machine's books as it is sent to a screen that may hold an earlier picture of it. Every answer carries the mark
`picture`. A read that names a mark still kept here (`since`), of the same books, gets for each book only the rows that changed or
were added (`items`), the ids of those that left it (`gone`) and, when laying these over the rows it holds would not give the order
of the whole list, that order (`order`); the answer repeats `since`. Every other read gets every row. Of a picture only the
fingerprint of the JSON of each row is kept, never the row. Used by `routes/deck_operator.py`.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
from collections import OrderedDict
from collections.abc import Iterable
from typing import Any

#: How many pictures are kept: several devices read the list, each holding its own; the one unused longest leaves first.
PICTURES_KEPT = 16
#: The length of the fingerprint of a row: 128 bits, so that two texts of a row do not meet.
_PRINT_BYTES = 16
_MARK_BYTES = 9

#: By book name, in the order of the answer: row id → fingerprint, in the order of the rows.
Picture = dict[str, dict[int, bytes]]


class ListPictures:
    """The pictures of the list the screens were given, by mark."""

    def __init__(self) -> None:
        self._kept: OrderedDict[str, Picture] = OrderedDict()
        self._guard = threading.Lock()

    def written(self, answer: dict[str, Any], since: str | None) -> bytes:
        """The JSON of `answer`, a whole list, each row of it written once; only what differs from the picture `since` when that one
        is kept and of the same books. `answer` is not changed."""
        with self._guard:
            held = self._kept.get(since) if since else None
        if held is not None and list(held) != [book["name"] for book in answer["books"]]:
            held = None
        picture: Picture = {}
        books = []
        for book in answer["books"]:
            rows = {row["id"]: _encoded(row) for row in book["items"]}
            picture[book["name"]] = {number: _fingerprint(text) for number, text in rows.items()}
            books.append(_book_json(book, rows, picture[book["name"]], None if held is None else held[book["name"]]))
        marks = {"picture": self._keep(picture), **({} if held is None else {"since": since})}
        return _object_json({**answer, **marks}, "books", _list_json(books))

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


def _book_json(book: dict[str, Any], rows: dict[int, bytes], prints: dict[int, bytes], held: dict[int, bytes] | None) -> bytes:
    """A book of the answer with its rows as written in `rows`: every one of them, or what differs from the prints `held`."""
    if held is None:
        return _object_json(book, "items", _list_json(rows.values()))
    changed = [text for number, text in rows.items() if held.get(number) != prints[number]]
    told: dict[str, Any] = {"gone": [number for number in held if number not in prints]}
    laid = [*(number for number in held if number in prints), *(number for number in prints if number not in held)]
    if laid != list(prints):
        told["order"] = list(prints)
    return _object_json({**book, **told}, "items", _list_json(changed))


def _encoded(value: Any) -> bytes:
    """`value` as `JSONResponse` writes it. Bytes, so that joining a book's rows does not copy them as wide text."""
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _fingerprint(text: bytes) -> bytes:
    return hashlib.blake2b(text, digest_size=_PRINT_BYTES).digest()


def _list_json(written: Iterable[bytes]) -> bytes:
    return b"[%s]" % b",".join(written)


def _object_json(values: dict[str, Any], name: str, written: bytes) -> bytes:
    """The object `values` with the value of `name` taken from `written`, which is its JSON already."""
    return b"{%s}" % b",".join(b"%s:%s" % (_encoded(key), written if key == name else _encoded(value)) for key, value in values.items())
