"""Read the path of a page that is gone as what a rename of the tier folders leaves unchanged.

Called by `backend/routes/files.py` when the page port has no file at a path. This file only computes: it reads no file.
`tier_folder_search` looks for the file.

Two shapes of path can be followed. A page of a tab (`…/pages/<tab id>/<rest>`) is known by the tab's id, which no
other tab has, so everything above `pages` may have changed. A page of a tier (`<root>/<group>/<name>/…/<kind>/<rest>`)
is followed only when what changed is the chain of tier folders: the root above it and everything below it stay.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend._common.tab_id import is_tab_id


@dataclass(frozen=True)
class MovedPage:
    """Where the file of a page that is gone may be now.

    root (str | None): the path above the tier folders, which the file is still below; None may be any folder
    tail (str): the path below the tier folder that holds the file, which is unchanged
    """

    root: str | None
    tail: str


def moved_page(path: str, tier_groups: tuple[str, ...], pages_folder: str) -> MovedPage | None:
    """What to look for in place of `path`, None when the path has neither shape.

    path (str): the path asked for, relative to the page origin's folder, with `/` between the names
    tier_groups (tuple[str, ...]): the names of the folders that hold the tiers just below
    pages_folder (str): the name of the folder that holds the folders of the tabs
    """
    names = path.split("/")
    if any(name in ("", ".", "..") for name in names):
        return None
    for at in range(len(names) - 3, -1, -1):
        if names[at] == pages_folder and is_tab_id(names[at + 1]):
            return MovedPage(None, "/".join(names[at:]))
    first = next((at for at, name in enumerate(names) if name in tier_groups), None)
    if first is None:
        return None
    below = first
    while below + 2 < len(names) and names[below] in tier_groups:
        below += 2
    # a file right in a tier folder, or in a folder that holds tiers, has no folder of a kind to know it by
    if len(names) - below < 2 or names[below] in tier_groups:
        return None
    return MovedPage("/".join(names[:first]), "/".join(names[below:]))
