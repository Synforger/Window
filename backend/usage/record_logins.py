"""Which login each answer of a conversation record was made under. Claude Code writes the login it runs on into the
record (`session-owner` rows) as it goes, and an answer is of the note before it. Reads the record, once as far as it
goes. Used by `answer_accounts.py`.
"""
from __future__ import annotations

import json
import logging
import threading
from collections.abc import Mapping

from backend.usage.appended_lines import AppendedLines
from backend.usage.login_marks import login_mark

logger = logging.getLogger(__name__)


class RecordLogins:
    """The logins of the answers of one record.

    A note is not written with the answer: one written by a process that has just taken the conversation over may follow
    its first answers. So when a note names another login than the one before it, the answers between the two are of
    neither for certain, and are left without one.
    """

    def __init__(self, path: str) -> None:
        self._lines = AppendedLines(path)
        self._path = path
        self._lock = threading.Lock()
        self._revision = 0
        self._reset()

    def load(self) -> Mapping[str, str | None]:
        """The message id of every answer the record holds now → the mark of its login (`login_marks.login_mark`),
        None where the record does not tell. Empty for a record that cannot be read."""
        return self.load_revised()[1]

    def load_revised(self) -> tuple[int, Mapping[str, str | None]]:
        """The revision of what is told, and `load`. The revision is another than before once a mark told earlier has
        been taken back or the record has been read from the start again; answers added do not change it."""
        with self._lock:
            try:
                restarted, lines = self._lines.load_new()
                if restarted:
                    self._reset()
                    self._revision += 1
                for line in lines:
                    self._take(line)
            except OSError:
                logger.info("record not read for its logins: %s", self._path, exc_info=True)
            return self._revision, dict(self._logins)

    def _reset(self) -> None:
        self._logins: dict[str, str | None] = {}
        self._noted: str | None = None
        #: the answers since the latest note: the next one may take their login back
        self._since_note: list[str] = []

    def _take(self, line: bytes) -> None:
        if b'"assistant"' not in line and b'"session-owner"' not in line:
            return
        try:
            row = json.loads(line.decode("utf-8", errors="replace"))
        except ValueError:
            return
        if not isinstance(row, dict):
            return
        if row.get("type") == "session-owner":
            self._take_note(row)
        elif row.get("type") == "assistant":
            message = row.get("message")
            key = str(message.get("id") or "") if isinstance(message, dict) else ""
            if key and key not in self._logins:
                self._logins[key] = self._noted
                self._since_note.append(key)

    def _take_note(self, row: dict) -> None:
        account, organization = row.get("accountUuid"), row.get("organizationUuid")
        if not (isinstance(account, str) and account and isinstance(organization, str) and organization):
            return
        noted = login_mark(account, organization)
        if noted != self._noted:
            for key in self._since_note:
                if self._logins[key] is not None:
                    self._logins[key] = None
                    self._revision += 1
        self._noted = noted
        self._since_note = []
