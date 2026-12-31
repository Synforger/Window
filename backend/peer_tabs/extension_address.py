"""Where this screen opens an extension of another machine. Pure. Called by `peer_extensions.py`.

The address is absolute and on the other machine's side: what its settings write for the tab (the tier's, else the one
for every tab), else its host name at the extension's `https_port`, else the extension's place under the address the
machine is reached at. Nothing of this machine and nothing of a loopback is given: the screen cannot open an extension
of its own by it.
"""
from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from urllib.parse import urlsplit

from backend._common.config import EXTENSION_ID_RE

_DEFAULT_PORTS = {"http": 80, "https": 443}


def is_extension_id(value: object) -> bool:
    return isinstance(value, str) and EXTENSION_ID_RE.match(value) is not None


def place_of(ext_id: str) -> str:
    """The path an extension is served at; built from the id, so the other machine cannot name another."""
    return f"/ext/{ext_id}/"


def is_served_at_its_place(row: dict, tab_id: str, peer_url: str) -> bool:
    """Whether the tab's address of the extension `row` is its place alone, which is there only when it is served."""
    return _port_of(row) is None and _written_address(row, tab_id, peer_url) is None


def extension_address(row: dict, tab_id: str, peer_url: str, screen_hosts: Iterable[str]) -> str | None:
    """The address this screen opens the extension `row` of the other machine's list at, for its tab `tab_id`; None when
    that address is not one to open from here.

    screen_hosts: the host names (with or without a port) this screen asked this machine by
    """
    address = _written_address(row, tab_id, peer_url)
    if address is None:
        if (port := _port_of(row)) is not None:
            host = urlsplit(peer_url).hostname or ""
            host = f"[{host}]" if ":" in host else host
            address = f"https://{host}:{port}{place_of(row['id'])}"
        else:
            address = peer_url.rstrip("/") + place_of(row["id"])
    return address if _may_be_opened(address, screen_hosts) else None


def _port_of(row: dict) -> int | None:
    port = row.get("https_port")
    return port if isinstance(port, int) and not isinstance(port, bool) and 0 < port <= 65535 else None


def _written_address(row: dict, tab_id: str, peer_url: str) -> str | None:
    """The address the other machine's settings write for the tab. An extension with a port of its own never gets the
    origin of that machine's client (a page there reads what its screen stored), as on that machine's own screen."""
    by_tab = row.get("tab_urls")
    written = (by_tab.get(tab_id) if isinstance(by_tab, dict) else None, row.get("url"))
    return next((url for url in written
                 if isinstance(url, str) and url and (_port_of(row) is None or _origin(url) != _origin(peer_url))), None)


def _origin(url: str) -> tuple[str, str | None, int | None] | None:
    try:
        parts = urlsplit(url)
        return parts.scheme, parts.hostname, parts.port or _DEFAULT_PORTS.get(parts.scheme)
    except ValueError:  # e.g. an unclosed `[` of an IPv6 host, or a port that is no number
        return None


def _host_name(host: str) -> str:
    """The host name of a `Host` header's value, without its port."""
    try:
        return (urlsplit(f"//{host}").hostname or "").rstrip(".")
    except ValueError:
        return ""


def _is_loopback(host: str) -> bool:
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def _may_be_opened(address: str, screen_hosts: Iterable[str]) -> bool:
    origin = _origin(address)
    if origin is None or origin[0] not in _DEFAULT_PORTS or not origin[1]:
        return False
    host = origin[1].rstrip(".")
    return not _is_loopback(host) and host not in {_host_name(one) for one in screen_hosts}
