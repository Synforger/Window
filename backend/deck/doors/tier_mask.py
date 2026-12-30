"""The tiers an answer of Deck names, found and hidden. The client itself writes the id of a tier into a row and into its record (`owner`,
`assignee`, `by_tier`, the two sides of a change) and the path of a tier's folder into `work_path`, so no guard judged those words when they
were written, and the names of the folders in them say where a tab works. Free text is left alone: the guard judged it when it was written.
Pure: who may be shown which tier is `tier_sight.py`'s. Used by `relay/relay_route.py` (the answers to the tabs) and `relay/relay_take.py`.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Collection

from backend.deck.doors.tier_id import is_tier_id, make_tier_id, split_tier_id

#: What stands in an answer for a tier the reader may not be shown.
HIDDEN_TIER = "(この機械から見えない段)"
#: The keys whose text is a tier id when it has the form of one, whatever letters the names of its folders hold.
TIER_KEYS = frozenset({"owner", "assignee", "reviewer", "by_tier", "hidden_by_tier", "tier", "to", "told", "counterpart_tab"})
#: The keys that hold the path of a row's folder, from the folder of the agent (`tiers/<A>/tiers/<B>/work/<number>-<name>`).
PATH_KEYS = frozenset({"work_path", "moved_from"})
#: The keys of the two sides of a change, which hold what the key above them holds.
SIDE_KEYS = frozenset({"from", "to"})
#: The keys that tell the agent whose folder a `work_path` beside them starts from, the nearest holder first.
_AGENT_KEYS = ("assignee", "owner", "by_tier")
_TIER_OF_PATH = re.compile(r"((?:tiers/[^/]+/)*tiers/[^/]+)/work/")

Turn = Callable[[str, str], str]


def tiers_named(answer: Any, agent_id: str) -> set[str]:
    """The ids of the tiers `answer` names. A path with nothing beside it that tells its agent is read as one of `agent_id`."""
    found: set[str] = set()

    def note(tier_id: str, text: str) -> str:
        found.add(tier_id)
        return text

    _walk(answer, None, agent_id, note)
    return found


def with_tiers_hidden(answer: Any, agent_id: str, hidden: Collection[str]) -> Any:
    """`answer` with each text that names a tier of `hidden` replaced by `HIDDEN_TIER`."""
    return _walk(answer, None, agent_id, lambda tier_id, text: HIDDEN_TIER if tier_id in hidden else text)


def _walk(value: Any, key: str | None, agent_id: str, turn: Turn) -> Any:
    """`value`, found under `key`, with every text that names a tier given to `turn` (the tier's id, the text) and replaced by its answer."""
    if isinstance(value, dict):
        agent = _agent_beside(value) or agent_id
        return {name: _walk(part, _key_of(name, key), agent, turn) for name, part in value.items()}
    if isinstance(value, list):
        return [_walk(part, key, agent_id, turn) for part in value]
    if not isinstance(value, str):
        return value
    tier_id = _tier_of(value, key, agent_id)
    return value if tier_id is None else turn(tier_id, value)


def _key_of(name: str, above: str | None) -> str:
    return above if name in SIDE_KEYS and above is not None and above in TIER_KEYS | PATH_KEYS else name


def _tier_of(text: str, key: str | None, agent_id: str) -> str | None:
    """The tier `text` names, None for none. Under a key of free text only a text with no space counts (a sentence may begin with a tier id)."""
    if key in PATH_KEYS:
        found = _TIER_OF_PATH.match(text)
        return make_tier_id(agent_id, found.group(1)) if found is not None else None
    if not is_tier_id(text):
        return None
    return text if key in TIER_KEYS or not any(letter.isspace() for letter in text) else None


def _agent_beside(row: dict[str, Any]) -> str | None:
    for name in _AGENT_KEYS:
        party = row.get(name)
        if isinstance(party, str) and is_tier_id(party) and (parts := split_tier_id(party)) is not None:
            return parts[0]
    return None
