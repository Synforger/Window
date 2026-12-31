"""The `--see "<title>: <path or URL>"` of `tabs deck` (`add`, `set`, `ask`): what the operator opens to see what a row is about, given once for each thing. A path must be
there on this machine, and is written from the home folder (`~/...`) so that the row does not hold the name of the machine's user. Used by `cli/deck_plan.py`.
"""
from __future__ import annotations

from pathlib import Path

from backend.deck.rules.look_at import split_entry

SEE_OPTION = "--see"
# `ask` says with this that there is nothing to open, so that a question with no document is a choice and not something forgotten.
NO_SEE_SWITCH = "--no-see"
SEE_FORM = f"{SEE_OPTION} \"<題>: <~/ から始まる path か URL>\""


class BadLookAt(Exception):
    """A `--see` that cannot be used; `str(error)` says why."""


def take_look_at(words: list[str]) -> tuple[list[str], list[str]]:
    """`words` without the `--see <entry>` pairs, and the entries in the order they stand. Raises `BadLookAt`."""
    kept: list[str] = []
    entries: list[str] = []
    index = 0
    while index < len(words):
        if words[index] != SEE_OPTION:
            kept.append(words[index])
            index += 1
            continue
        if index + 1 >= len(words):
            raise BadLookAt(f"{SEE_OPTION} の値がありません。 {SEE_FORM} の形で書きます")
        entries.append(_entry_of(words[index + 1]))
        index += 2
    return kept, entries


def _entry_of(text: str) -> str:
    parts = split_entry(text)
    if parts is None:
        raise BadLookAt(f"{SEE_FORM} の形で書きます (題は操作者が読む言葉): {text}")
    title, target = parts
    if target.startswith(("http://", "https://")):
        return f"{title}: {target}"
    path = Path(target).expanduser()
    if not path.exists():
        raise BadLookAt(f"{SEE_OPTION} の path がこの機械にありません: {target}")
    return f"{title}: {_from_home(path, is_folder=target.endswith('/') or path.is_dir())}"


def _from_home(path: Path, *, is_folder: bool) -> str:
    home = Path.home()
    written = f"~/{path.relative_to(home)}" if path.is_relative_to(home) else str(path)
    return f"{written}/" if is_folder else written
