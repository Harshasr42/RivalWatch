"""SSRF guard: every outbound fetch of a user-supplied URL must resolve to public (global) IP addresses only.

Blocks loopback, private, link-local (incl. 169.254.169.254 metadata), CGNAT, multicast, reserved, unspecified and
IPv4-mapped/compat IPv6 targets, non-http(s) schemes, credentials in the URL and non-standard ports. Exceptions:
ALLOW_PRIVATE_HOSTS (env or .env; "host", "host:port" or "host:lo-hi", comma-separated) and hosts registered at
runtime by the local fixture server (`allow`). Residual risk: DNS rebinding between this check and the connect
(TOCTOU) - see docs/THREAT_MODEL.md.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import threading
from urllib.parse import urlsplit

import httpx

from .errors import Err, Ok, Result

STANDARD_PORTS = {None, 80, 443}
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")
_runtime: set[str] = set()  # "host:port" registered by in-process fixture servers (tests / eval / demo)
_lock = threading.Lock()


class BlockedURL(httpx.RequestError):
    """Raised by the httpx hook; an httpx.HTTPError, so existing network-error handling reports it."""


def allow(origin: str) -> None:
    """Allow one local origin (e.g. the fixture server's http://127.0.0.1:PORT) for this process."""
    p = urlsplit(origin)
    with _lock:
        _runtime.add(f"{p.hostname}:{p.port}")


def _allowlisted(host: str, port: int | None) -> bool:
    port = port or 80
    with _lock:
        if f"{host}:{port}" in _runtime:
            return True
    raw = os.environ.get("ALLOW_PRIVATE_HOSTS")
    if raw is None:
        from .config import get_settings
        raw = get_settings().allow_private_hosts
    for entry in (e.strip().lower() for e in raw.split(",") if e.strip()):
        m = _ENTRY.fullmatch(entry)  # IPv6 entries need brackets: [::1]:8000
        if not m or (m["v6"] or m["h"]) != host:
            continue
        if m["lo"] is None or int(m["lo"]) <= port <= int(m["hi"] or m["lo"]):
            return True
    return False


_ENTRY = re.compile(r"(?:\[(?P<v6>[^\]]+)\]|(?P<h>[^:\[\]]+))(?::(?P<lo>\d+)(?:-(?P<hi>\d+))?)?")


def _public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped or ip.sixtofour
        if mapped is not None:
            return _public(mapped)
    return ip.is_global and not ip.is_multicast  # is_global excludes private, loopback, link-local, CGNAT, reserved


def _resolve(host: str, port: int) -> list[str]:
    return [ai[4][0] for ai in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def check_url(url: str, unresolvable_ok: bool = False) -> Result[str]:
    """Ok(url) if the URL may be fetched, else Err("blocked_url", reason). Resolves the host (DNS).
    unresolvable_ok: input validation only - a name that does not resolve *now* is accepted; the fetch-time check,
    which is the real enforcement, runs again on every request."""
    try:
        p = urlsplit(url.strip())
        port = p.port
    except ValueError:
        return Err("blocked_url", "malformed URL")
    if p.scheme not in ("http", "https"):
        return Err("blocked_url", f"unsupported URL scheme: {p.scheme or '(none)'}")
    host = (p.hostname or "").lower()
    if not host:
        return Err("blocked_url", "URL has no host")
    if p.username is not None or p.password is not None:
        return Err("blocked_url", "credentials in URLs are not allowed")
    if _allowlisted(host, port):
        return Ok(url)
    if port not in STANDARD_PORTS:
        return Err("blocked_url", f"non-standard port {port} is not allowed")
    try:
        addrs = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addrs = [ipaddress.ip_address(a.split("%")[0]) for a in _resolve(host, port or 443)]
        except (socket.gaierror, UnicodeError, OSError):
            if unresolvable_ok and not host.endswith(_LOCAL_SUFFIXES) and host != "localhost":
                return Ok(url)
            return Err("blocked_url", f"host does not resolve: {host}")
    bad = next((a for a in addrs if not _public(a)), None)
    if bad is not None or not addrs:
        return Err("blocked_url", f"{host} resolves to a non-public address ({bad}); private networks are not fetched")
    return Ok(url)


def _hook(request: httpx.Request) -> None:
    r = check_url(str(request.url))
    if isinstance(r, Err):
        raise BlockedURL(r.reason, request=request)


def client(**kwargs) -> httpx.Client:
    """httpx.Client whose every request - including each redirect hop - passes check_url."""
    hooks = kwargs.pop("event_hooks", {}) or {}
    hooks = {**hooks, "request": [_hook, *hooks.get("request", [])]}
    return httpx.Client(event_hooks=hooks, **kwargs)


def get(url: str, **kwargs) -> httpx.Response:
    """Guarded drop-in for httpx.get (redirects checked hop by hop)."""
    with client() as c:
        return c.get(url, **kwargs)
