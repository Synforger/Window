"""Every sample notebook of the end-to-end scenarios (`tests/e2e/helpers/load_*.py`) goes into a new book under the rules Deck has now.

The scenarios run at night, not on a pull request, so a rule that asks for a new field would leave a sample refused until the night after it is merged.
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest

from backend.deck.service import read_service, review_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import Level

HELPERS = Path(__file__).resolve().parents[3] / "tests" / "e2e" / "helpers"
TAB, OTHER_TAB = "ses_sample000001", "ses_sample000002"
#: What each loader takes after the file of its notebook.
ARGUMENTS: dict[str, tuple[str, ...]] = {
    "load_deck_sample.py": (),
    "load_gantt_ends_deck_sample.py": (),
    "load_long_deck_sample.py": (),
    "load_picture_deck_sample.py": (),
    "load_proposals_deck_sample.py": (TAB,),
    "load_sheet_event.py": (),
    "load_talk_deck_sample.py": (TAB, OTHER_TAB),
    "load_tier_scope_deck_sample.py": (),
    "load_two_machines_deck_sample.py": ("laptop", TAB),
    "load_week_titles_deck_sample.py": (),
}
#: Fills the sample of the load watch (processes and memory), not a notebook of Deck.
NOT_A_NOTEBOOK = frozenset({"load_sample.py"})


def test_every_loader_of_a_notebook_is_tried():
    assert {path.name for path in HELPERS.glob("load_*.py")} - NOT_A_NOTEBOOK == set(ARGUMENTS)


@pytest.mark.parametrize("name", sorted(ARGUMENTS))
def test_a_sample_goes_into_a_new_notebook(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sys, "path", list(sys.path))  # each loader puts the repository on the path for itself
    loader = runpy.run_path(str(HELPERS / name))
    assert loader["main"]([str(tmp_path / "sample.sqlite3"), *ARGUMENTS[name]]) == 0


def test_the_long_sample_holds_what_the_screens_over_it_draw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The scenario that no screen lets its content out of its frame reads these: news of a row done (read at the time now, so it must not age out), a milestone and rows in the run."""
    monkeypatch.setattr(sys, "path", list(sys.path))
    loader = runpy.run_path(str(HELPERS / "load_long_deck_sample.py"))
    assert loader["main"]([str(tmp_path / "sample.sqlite3")]) == 0
    with DeckDatabase.open(tmp_path / "sample.sqlite3") as database:
        rows = read_service.list_items(database)
        assert review_service.unseen_done(database), "no news of a row done"
        assert any(row.level is Level.MILESTONE for row in rows), "no milestone"
        assert any(row.run_at for row in rows), "no row in the run"
