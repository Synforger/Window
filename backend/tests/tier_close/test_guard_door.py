"""The guard's script is called without the conversation id of a Claude Code tool (`guard_door.WITHHELD_VARIABLES`).

With `CLAUDE_CODE_SESSION_ID` in its environment, the guard's `tier-archive.sh` takes the call for a tool call of that
conversation and asks for a message the operator typed there; the backend calls it for the operator's door. The script
here is the test's own: it answers with what it saw in that variable.
"""

from __future__ import annotations

import asyncio
import stat

from backend.tier_close import guard_door

SCRIPT = """#!/bin/bash
printf '{"from":"%s","to":"%s","refused":null,"lines_naming_old_path":0,"stops_first":0}\\n' \\
  "${CLAUDE_CODE_SESSION_ID:-none}" "${KEPT_FOR_THE_TEST:-none}"
"""


def test_the_script_does_not_see_the_conversation_id_of_a_tab_and_sees_the_rest(monkeypatch, tmp_path):
    script = tmp_path / "tier-archive.sh"
    script.write_text(SCRIPT)
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(guard_door, "script_path", lambda: script)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "a-tab-s-conversation")
    monkeypatch.setenv("KEPT_FOR_THE_TEST", "kept")
    answer = asyncio.run(guard_door.archive("agents/a/tiers/X", "operator-door", dry_run=True))
    assert (answer.source, answer.destination, answer.refused) == ("none", "kept", None)


def test_the_script_is_found_at_the_entry_to_the_guard_wherever_the_guard_s_folder_is(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(guard_door, "PLATFORM_ROOT", tmp_path / "platform")
    assert guard_door.script_path() is None
    for name in ("OldName", "NewName"):
        folder = tmp_path / "platform" / "tools" / name / "scripts"
        folder.mkdir(parents=True)
        (folder / "tier-archive.sh").write_text(SCRIPT)
        entry = tmp_path / ".git-hooks" / "scripts"
        entry.parent.mkdir(exist_ok=True)
        entry.unlink(missing_ok=True)
        entry.symlink_to(folder)
        found = guard_door.script_path()
        assert found is not None and found.resolve() == (folder / "tier-archive.sh").resolve()
    monkeypatch.setattr(guard_door, "PLATFORM_ROOT", None)
    assert guard_door.script_path() is None
