"""What the close of a conversation recorded about the operator's prompts it numbered: which it settled, which it left
open and whose mark cannot be read. `routes/operator_last.py` asks this to leave the settled prompts out of the envelope
that starts the next conversation.

The close numbers the prompts it took in `journal/<date>/session-NN-operator-words.jsonl` of the tab's tier folder
(numbered from 1 in the file's order, each row with the conversation it was typed in) and marks each number as
`- <n>. <HH:MM> 「…」 → <destination>` in one of two places:

- the tier's `log.md`: the `### 言われた事` section of the entry headed with that date that has `- 回: NN` and, when the
  entry names a tab, this tab
- `journal/<date>/session-NN.md`, its `## 言われた事` section: the older form, read where the log holds no such section

A destination that starts with `まだ` leaves the prompt open; any other one settles it (= done, or moved to where it is
followed up).
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

#: The date folders of the journal read (= newest first; a conversation spans a day or two)
_JOURNAL_DAYS = 3
_WORDS_FILE = re.compile(r"session-(\d+)-operator-words\.jsonl")
_LOG_ENTRY = re.compile(r"^## (\d{4}-\d{2}-\d{2}) \d{2}:\d{2}")
_LOG_TURN = re.compile(r"^- 回:\s*0*(\d+)\s*$")
_LOG_TAB = re.compile(r"^- tab:\s*(\S+)")
_LOG_SAID = re.compile(r"^### 言われた事(?![^\s(（])")
_LOG_SECTION_END = re.compile(r"^#{1,3}\s")
_JOURNAL_SAID = "## 言われた事"
_ITEM = re.compile(r"^- (\d+)\.")
# The arrow of a destination follows the closing mark of the quoted prompt, or of a bracket after the time
_DESTINATION = re.compile(r"[」)）]\s*→\s*[*`]*\S")
_OPEN = re.compile(r"[」)）]\s*→\s*[*`]*まだ")


def said_marks(section: list[str]) -> dict[int, bool]:
    """`{number: settled}` of the items of a `言われた事` section. An item with no destination is not in it. An item runs
    until the next numbered line (= a quoted prompt may hold several lines)."""
    items: list[tuple[int, list[str]]] = []
    for line in section:
        if found := _ITEM.match(line):
            items.append((int(found.group(1)), [line]))
        elif items:
            items[-1][1].append(line)
    marks: dict[int, bool] = {}
    for number, lines in items:
        text = "\n".join(lines)
        if _DESTINATION.search(text):
            marks[number] = not _OPEN.search(text)
    return marks


def log_section(log: str, day: str, turn: int, tab: str) -> list[str] | None:
    """The lines under `### 言われた事` of the entries of a tier's log.md headed `day` that have `- 回: turn` and name
    `tab` or no tab. → None when no such entry has the section."""
    entries: list[tuple[str, list[str]]] = []
    for line in log.splitlines():
        if heading := _LOG_ENTRY.match(line):
            entries.append((heading.group(1), []))
        elif entries:
            entries[-1][1].append(line)
    section: list[str] | None = None
    for date, lines in entries:
        start = next((index for index, line in enumerate(lines) if _LOG_SAID.match(line)), None)
        if date != day or start is None:
            continue
        # Only the lines above the section say whose entry it is (= a quoted prompt cannot)
        head = lines[:start]
        turns = [int(found.group(1)) for line in head if (found := _LOG_TURN.match(line))]
        tabs = [found.group(1) for line in head if (found := _LOG_TAB.match(line))]
        if turn not in turns or (tabs and tab not in tabs):
            continue
        section = section or []
        for line in lines[start + 1:]:
            if _LOG_SECTION_END.match(line):
                break
            section.append(line)
    return section


def journal_section(journal: str) -> list[str] | None:
    """The lines under `## 言われた事` of a journal (= a heading may go on with `(= …)`). → None without the heading."""
    section: list[str] | None = None
    inside = False
    for line in journal.splitlines():
        if line.startswith("## "):
            inside = line.startswith(_JOURNAL_SAID)
            if inside:
                section = section or []
        elif inside and section is not None:
            section.append(line)
    return section


def _read(path: Path) -> str:
    """The text of `path`, or "" when there is none or it cannot be read (= logged)."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeError):
        logger.warning("rollover: a file of the close could not be read: %s", path)
        return ""


def _numbered(words_file: Path, conversation: str) -> dict[int, str]:
    """`{number: time}` of the prompts of `conversation` in a file of numbered words."""
    try:
        rows = [json.loads(line) for line in _read(words_file).splitlines() if line.strip()]
    except ValueError:
        logger.warning("rollover: the numbered words of a close could not be read: %s", words_file)
        return {}
    return {number: str(row.get("ts") or "") for number, row in enumerate(rows, start=1)
            if isinstance(row, dict) and row.get("session") == conversation}


def keeps_closes(tier_folder: Path) -> bool:
    """Whether closes are written in this tier folder (= it has a log.md or a journal folder)."""
    return (tier_folder / "log.md").is_file() or (tier_folder / "journal").is_dir()


def close_marks(tier_folder: Path, tab: str, conversation: str) -> dict[str, bool | None]:
    """`{time: settled}` of the prompts of `conversation` (= its record's name) that a close numbered. None = numbered,
    but no mark of it could be read."""
    marks: dict[str, bool | None] = {}
    days = sorted((tier_folder / "journal").glob("*/"), reverse=True)[:_JOURNAL_DAYS]
    log = _read(tier_folder / "log.md")
    # Oldest first, so that what a later close says of a prompt is what stays
    for day in reversed(days):
        for words_file in sorted(day.glob("session-*-operator-words.jsonl")):
            name = _WORDS_FILE.fullmatch(words_file.name)
            numbered = _numbered(words_file, conversation) if name else {}
            if not name or not numbered:
                continue
            section = log_section(log, day.name, int(name.group(1)), tab)
            if section is None:
                section = journal_section(_read(words_file.with_name(f"session-{name.group(1)}.md")))
            said = said_marks(section or [])
            for number, time in numbered.items():
                if number in said:
                    marks[time] = said[number]
                else:
                    marks.setdefault(time, None)
    return marks
