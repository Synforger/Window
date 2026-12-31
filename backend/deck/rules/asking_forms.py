"""Whether words of the operator's read as a request to do work, which is what `tabs deck run` may rest a row on. The forms are the lines of
`asking_forms.txt` (the file is the truth; nothing here names one). A doubtful sentence passes. Pure over the text, reading the file once.
Used by `service/run_service.py`.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from backend.deck.rules.request_words import without_input_marks

FORMS_FILE = Path(__file__).with_name("asking_forms.txt")
# What ends a clause of English; a space does not, it stands between the words of one.
CLAUSE_MARKS = "。、.,!?！？…・「」『』()（）\n\r\t"
# Spoken Japanese often carries no other mark than a space between two sentences.
CLAUSE_ENDS = CLAUSE_MARKS + "　 "


def _alternatives(forms: list[str]) -> str:
    """The forms as one group of a pattern, the longest first; an English form matches only as whole words."""
    ordered = sorted(forms, key=len, reverse=True)
    return "(?:" + "|".join(rf"(?<![a-z]){re.escape(form)}(?![a-z])" if form.isascii() else re.escape(form) for form in ordered) + ")"


@lru_cache(maxsize=1)
def _patterns() -> tuple[re.Pattern[str], re.Pattern[str]]:
    """The pattern of what is taken out first, and the pattern of a request."""
    forms: dict[str, list[str]] = {}
    heading = ""
    for line in (raw.strip() for raw in FORMS_FILE.read_text(encoding="utf-8").splitlines()):
        if line.startswith("["):
            heading = line.strip("[]")
        elif line and not line.startswith("#"):
            forms.setdefault(heading, []).append(line.casefold())
    begins = f"(?:^|(?<=[{re.escape(CLAUSE_ENDS)}]))"
    ends = f"(?=[{re.escape(CLAUSE_ENDS)}]|$)"
    english_begins = f"(?:^|(?<=[{re.escape(CLAUSE_MARKS)}]))[ ]*"
    request = "|".join((
        _alternatives(forms["anywhere"]),
        f"{_alternatives(forms['clause_end'])}{_alternatives(forms['after_end'])}*{ends}",
        f"{begins}{_alternatives(forms['whole'])}{ends}",
        f"{english_begins}{_alternatives(forms['clause_start'])}",
    ))
    return re.compile(_alternatives(forms["never"])), re.compile(request)


def reads_as_a_request(words: str) -> bool:
    """Whether `words` hold a form of a request."""
    never, request = _patterns()
    text = never.sub("\0", without_input_marks(words).strip().casefold())
    return request.search(text) is not None
