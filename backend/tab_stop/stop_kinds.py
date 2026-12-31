"""The kinds of stop a tab can stand at, as the client names them. Pure.

Used by `stop_reason.py`, `alert_judgement.py` and `alert_words.py`.
"""
from __future__ import annotations

LOGIN = "login"
BILLING = "billing"
ORGANIZATION = "organization"
ACCOUNT_ON_HOLD = "account_on_hold"
CLOUD_CREDENTIAL = "cloud_credential"
MODEL = "model"
NETWORK_SETUP = "network_setup"
OUTPUT_LIMIT = "output_limit"
BAD_REQUEST = "bad_request"
UNKNOWN = "unknown"
USAGE_LIMIT = "usage_limit"
HOLD_LINE = "hold_line"

# The `error` of the row Claude Code writes for an error no message gets past → the kind. A `server_error` reaches here
# only for a fault of the network's setup (a certificate, a gateway): the passing ones are carried on.
_KINDS_BY_ERROR = {
    "authentication_failed": LOGIN,
    "billing_error": BILLING,
    "oauth_org_not_allowed": ORGANIZATION,
    "account_on_hold": ACCOUNT_ON_HOLD,
    "cloud_credential_error": CLOUD_CREDENTIAL,
    "model_not_found": MODEL,
    "server_error": NETWORK_SETUP,
    "max_output_tokens": OUTPUT_LIMIT,
    "invalid_request": BAD_REQUEST,
}
# The kinds that every tab of one login meets. The others belong to the conversation that met them: a model the account
# lacks stops only the tabs set to that model, while the other tabs of the login go on answering.
_LOGIN_WIDE = frozenset({LOGIN, BILLING, ORGANIZATION, ACCOUNT_ON_HOLD, CLOUD_CREDENTIAL, NETWORK_SETUP})


def kind_of_error(error: str) -> str:
    """The kind of the stop that an error row with this `error` leaves."""
    return _KINDS_BY_ERROR.get(error, UNKNOWN)


def is_login_wide(kind: str) -> bool:
    """Whether the stop is the login's and not the one conversation's: told once for all the tabs of the login."""
    return kind in _LOGIN_WIDE
