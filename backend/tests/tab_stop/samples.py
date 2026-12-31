"""Rows of a conversation record as Claude Code writes them when a turn ends on an error no message gets past. The
login row has the shape of real rows read from Claude Code 2.1.353 and 2.1.357, with ids and texts made up."""
from __future__ import annotations

from backend.tests.error_resume.samples import iso

LOGIN_WORDS = "Login reached its time limit · Please run /login"


def login_row(uuid: str, at: float) -> dict:
    return {
        "type": "assistant", "uuid": uuid, "parentUuid": "p0", "timestamp": iso(at), "sessionId": "claude-sid",
        "isSidechain": False, "isApiErrorMessage": True, "error": "authentication_failed",
        "apiErrorParams": {"login_expired": True}, "userType": "external", "entrypoint": "cli", "version": "2.1.357",
        "message": {
            "id": "msg-0", "type": "message", "role": "assistant", "model": "<synthetic>", "stop_reason": "stop_sequence",
            "stop_sequence": "", "usage": {"input_tokens": 0, "output_tokens": 0},
            "content": [{"type": "text", "text": LOGIN_WORDS}],
        },
    }


def answer_row(at: float, text: str = "done") -> dict:
    return {
        "type": "assistant", "uuid": f"a{int(at)}", "timestamp": iso(at), "isSidechain": False,
        "message": {"id": f"msg-{int(at)}", "type": "message", "role": "assistant", "stop_reason": "end_turn",
                    "usage": {"input_tokens": 3, "output_tokens": 5}, "content": [{"type": "text", "text": text}]},
    }
