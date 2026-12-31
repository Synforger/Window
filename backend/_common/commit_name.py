"""What a word that names a commit may look like, so that every mouth that takes one asks the same form. Pure. Used by `remote_run/request_judgement.py`,
`deck/rules/done_check_rules.py` and `routes/deck_peer.py`.
"""
from __future__ import annotations

import re

# A commit as `git rev-parse` takes it: 7 to 40 hexadecimal digits (a full name, or the start of one)
COMMIT_NAME_PATTERN = re.compile(r"^[0-9a-fA-F]{7,40}$")
