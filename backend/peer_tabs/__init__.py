"""Tabs of another machine on this screen: listed with this machine's tabs, read and written from here (see
`docs/reference/peer-tabs.md`)."""
from backend.peer_tabs.peer_board import PEER_CONN_PREFIX, PeerBoard, ShownPeer, board, shown_peers
from backend.peer_tabs.peer_gate import PeerGate, install
from backend.peer_tabs.peer_http import PeerAnswer, PeerUnconfirmed, PeerUnreachable
from backend.peer_tabs.refusals import NOT_HERE, SCREEN_ONLY, UNCONFIRMED, UNREACHABLE, refusal
from backend.peer_tabs.screen_follow import ScreenFollow

__all__ = [
    "NOT_HERE", "PEER_CONN_PREFIX", "SCREEN_ONLY", "UNCONFIRMED", "UNREACHABLE", "PeerAnswer", "PeerBoard",
    "PeerGate", "PeerUnconfirmed", "PeerUnreachable", "ScreenFollow", "ShownPeer", "board", "install", "refusal",
    "shown_peers",
]
