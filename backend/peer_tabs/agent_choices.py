"""The door the screen asks which other machines a new tab can be made on: one choice for each peer with `show_tabs`, the
agent whose tabs it lists. The choices come from the settings, so a machine that sleeps is offered too; only the agent's
name is asked of the machine. Beside it, the door that says what this machine is called: the list names the folder of its
own tabs so when another machine's tab heads their tier. Registered by `peer_gate.install`.
"""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Request

from backend._common import config as _config
from backend._common.local_door import from_this_machine
from backend.peer_tabs.peer_board import ShownPeer, shown_peers
from backend.peer_tabs.peer_http import PeerUnconfirmed, PeerUnreachable, ask

#: How long to wait for a machine to say what its agent is called: the choice waits for it.
NAME_TIMEOUT_SEC = 3.0

router = APIRouter()


@router.get("/peer-tabs/agents")
async def list_peer_agents(request: Request):
    """`[{peer, agent_id, display_name}]`, for a screen only: a program on this machine gets none."""
    if from_this_machine(request):
        return []
    return list(await asyncio.gather(*(_choice(peer) for peer in shown_peers().values())))


@router.get("/peer-tabs/here")
def name_this_machine() -> dict:
    """`{machine, display_name}`: the name the other machines call this one by, and the one the operator reads for it."""
    return {"machine": _config.MACHINE_NAME, "display_name": _config.MACHINE_DISPLAY_NAME}


async def _choice(peer: ShownPeer) -> dict:
    """The choice of one machine, under the name its agent has there, else the name this screen lists its tabs under."""
    name = await _name_there(peer) or _config.AGENTS.get(peer.as_agent, {}).get("display_name") or peer.agent
    return {"peer": peer.name, "agent_id": peer.agent, "display_name": name}


async def _name_there(peer: ShownPeer) -> str | None:
    try:
        answer = await ask(peer.url, "GET", "/agents", timeout_sec=NAME_TIMEOUT_SEC, is_cut_with_caller=True)
        agents = json.loads(answer.body) if answer.status == 200 else []
        return next((str(agent["display_name"]) for agent in agents if agent["id"] == peer.agent), None)
    except (PeerUnreachable, PeerUnconfirmed, ValueError, KeyError, TypeError):
        return None
