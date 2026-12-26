"""Who may call what: the host computer edits maps, guests only play, and nobody floods the server."""
from __future__ import annotations

import secrets
import threading
import time
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

from . import config

LOOPBACK = {"127.0.0.1", "::1", "testclient"}
LOCAL_NAMES = {"127.0.0.1", "::1", "localhost"}
GUEST_BODY_BYTES = 256 * 1024
HOST_BODY_BYTES = 64 * 1024 * 1024      # place files and boundary sets uploaded from the host computer
RATE_WINDOW_S = 600
SECURITY_HEADERS = [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"), (b"referrer-policy", b"no-referrer")]

_hits: dict[tuple[str, str], list[float]] = {}
_hits_lock = threading.Lock()


def _via_tunnel(request: Request) -> bool:
    """cloudflared connects from this computer, so the TCP peer looks local. Cloudflare marks the hop."""
    return bool(request.headers.get("cf-ray") or request.headers.get("cf-connecting-ip"))


def _peer_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def client_ip(request: Request) -> str:
    """Guest address for rate limits. Trust Cloudflare's client IP only on the local tunnel hop."""
    peer = _peer_ip(request)
    if peer in LOOPBACK and _via_tunnel(request):
        return (request.headers.get("cf-connecting-ip") or "").strip() or "tunnel"
    return peer


def _from_foreign_page(request: Request) -> bool:
    """Another website open in the host's browser also calls from this computer. Browsers name it in Origin."""
    origin = request.headers.get("origin")
    return bool(origin) and urlsplit(origin).hostname not in LOCAL_NAMES


def _on_admin_port(request: Request) -> bool:
    port = config.admin_port()
    server = (getattr(request, "scope", None) or {}).get("server")
    return port is not None and bool(server) and server[1] == port


def is_host(request: Request) -> bool:
    """The caller is on this computer, or knows HIDESEEK_ADMIN."""
    local = _peer_ip(request) in LOOPBACK or _on_admin_port(request)
    if local and not _via_tunnel(request) and not _from_foreign_page(request):
        return True
    secret, offered = config.admin_secret(), request.headers.get("x-hideseek-admin", "")
    return bool(secret) and secrets.compare_digest(offered.encode(), secret.encode())


def require_host(request: Request) -> None:
    if not is_host(request):
        raise HTTPException(403, "Only the host computer can change maps")


HOST_ONLY = [Depends(require_host)]


def rate_limit(action: str, limit: int, docker_limit: int):
    """Route dependency: at most `limit` calls per guest each RATE_WINDOW_S (all guests together in Docker)."""
    allowed = docker_limit if config.IN_DOCKER else limit

    def check(request: Request) -> None:
        now, key = time.time(), (client_ip(request), action)
        with _hits_lock:
            for k in [k for k, times in _hits.items() if now - times[-1] >= RATE_WINDOW_S]:
                del _hits[k]
            recent = [t for t in _hits.get(key, []) if now - t < RATE_WINDOW_S]
            if len(recent) >= allowed:
                raise HTTPException(429, "Too many tries. Wait a few minutes.")
            _hits[key] = [*recent, now]
    return Depends(check)


class Guard:
    """ASGI layer: caps request bodies as they stream in, and adds the browser security headers."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = HOST_BODY_BYTES if is_host(Request(scope)) else GUEST_BODY_BYTES
        seen = 0

        async def capped():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > limit:
                raise HTTPException(413, "That upload is too large")
            return message

        async def with_headers(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *SECURITY_HEADERS]}
            await send(message)

        await self.app(scope, capped, with_headers)
