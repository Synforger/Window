"""The lines the backend tells a tab for a refused decision are the lines the operator's screen shows: both are held to `frontend/tests/features/deck/refusedLines.json`."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.deck.doors.refused_press import SCREEN_WORDS_FILE, screen_words
from backend.deck.rules.refused_lines import refused_entries, refused_line

CASES_FILE = Path(__file__).resolve().parents[3] / "frontend" / "tests" / "features" / "deck" / "refusedLines.json"


@pytest.mark.parametrize("case", json.loads(CASES_FILE.read_text(encoding="utf-8")))
def test_each_refused_row_is_said_in_the_words_of_the_screen(case):
    assert SCREEN_WORDS_FILE.is_file()
    said = [refused_line(entry, case["titles"].get(str(entry.item_id), ""), screen_words()) for entry in refused_entries(case["rows"])]
    assert said == case["lines"]
