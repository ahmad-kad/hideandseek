"""Web Push: lock-screen notifications for players whose app is closed or in the background.

Implements the two pieces a push needs with `cryptography` alone: a VAPID token (RFC 8292) that
identifies this server to the browser's push service, and aes128gcm payload encryption (RFC 8291)
so the push service never sees the game text.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import struct
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

log = logging.getLogger("hideseek.push")

VAPID_SUBJECT = os.environ.get("HIDESEEK_VAPID_SUBJECT", "mailto:hideseek@localhost")
VAPID_TTL_S = 12 * 3600
PUSH_TTL_S = 15 * 60         # a question older than this is stale news; let the push service drop it
RECORD_SIZE = 4096
# The server posts to whatever endpoint a browser registers, so only real push services are allowed.
PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "push.apple.com",
              "notify.windows.com", "push.services.mozilla.com")
GONE = (404, 410)            # the browser unsubscribed or the subscription expired


class PushError(ValueError):
    """A subscription the server refuses to store."""


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def check_endpoint(endpoint: str) -> str:
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not any(host == h or host.endswith("." + h) for h in PUSH_HOSTS):
        raise PushError("Not a browser push service")
    return endpoint


def _public_bytes(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(payload: bytes, p256dh: str, auth: str, *, salt: bytes | None = None,
            server_key: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """One aes128gcm record for the subscription's keys (RFC 8291 section 3.4)."""
    ua_public = unb64u(p256dh)
    auth_secret = unb64u(auth)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_public = _public_bytes(server_key.public_key())
    shared = server_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)      # \x02: the last (only) record
    return salt + struct.pack("!IB", RECORD_SIZE, len(as_public)) + as_public + body


class Vapid:
    """The server's signing key, created on first use and kept in a file outside the repo."""

    def __init__(self, path: Path):
        self.path = path
        self._key: ec.EllipticCurvePrivateKey | None = None

    @property
    def key(self) -> ec.EllipticCurvePrivateKey:
        if self._key is None:
            if self.path.exists():
                self._key = serialization.load_pem_private_key(self.path.read_bytes(), password=None)
            else:
                self._key = ec.generate_private_key(ec.SECP256R1())
                self.path.write_bytes(self._key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                              serialization.NoEncryption()))
                os.chmod(self.path, 0o600)
                log.info("created VAPID key %s", self.path)
        return self._key

    @property
    def public_key(self) -> str:
        return b64u(_public_bytes(self.key.public_key()))

    def header(self, endpoint: str, now: float | None = None) -> str:
        parts = urlsplit(endpoint)
        claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int((now or time.time()) + VAPID_TTL_S), "sub": VAPID_SUBJECT}
        signing = (b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode()) + "."
                   + b64u(json.dumps(claims, separators=(",", ":")).encode()))
        r, s = decode_dss_signature(self.key.sign(signing.encode(), ec.ECDSA(hashes.SHA256())))
        token = signing + "." + b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
        return f"vapid t={token}, k={self.public_key}"


def alert_level(kind: str, role: str) -> str | None:
    """Which log lines are worth interrupting a player for. Mirrors `classify` in web/src/alerts.ts."""
    if kind == "question":
        return "urgent" if role == "hider" else None
    if kind == "answer":
        return "urgent" if role == "seeker" else None
    if kind == "overdue":
        return "urgent" if role == "hider" else "gentle"
    if kind == "curse":
        return None if role == "hider" else "urgent"
    if kind in ("warn", "endgame", "found", "round_end", "game_end"):
        return "urgent"
    if kind in ("phase", "cap"):
        return "gentle"
    return None


def role_of(game, pid: str) -> tuple[str | None, str]:
    p = game.players.get(pid)
    team = p.team if p else None
    r = game.round
    if r is None or team is None:
        return team, "spectator"
    return team, "hider" if team == r.hider else "seeker" if team in r.seekers else "spectator"


def notice_for(game, pid: str, entries: list[dict]) -> dict | None:
    """The one notification a player gets for a batch of new log lines, or None."""
    team, role = role_of(game, pid)
    urgent = [e for e in entries if (e["vis"] == "all" or team in e["vis"]) and alert_level(e["kind"], role) == "urgent"]
    if not urgent:
        return None
    body = urgent[-1]["text"] + (f" (+{len(urgent) - 1} more)" if len(urgent) > 1 else "")
    return {"title": game.name or "Hide X Hunt", "body": body, "tag": f"hs-{game.id}", "url": f"/#/l/{game.id}"}


class PushNotifier:
    """Holds every lobby's subscriptions and sends new urgent log lines to players not looking."""

    def __init__(self, store, key_path: Path | None = None, client: httpx.AsyncClient | None = None):
        self.store = store
        self.vapid = Vapid(key_path or Path(os.environ.get("HIDESEEK_VAPID_KEY") or Path(store.path).with_name(".vapid.pem")))
        self.client = client
        self.sent_upto: dict[str, int] = {}
        self.subs: dict[str, dict[str, dict]] = {}       # lobby -> endpoint -> {pid, p256dh, auth}
        for lobby, pid, endpoint, p256dh, auth in store.push_subs():
            self.subs.setdefault(lobby, {})[endpoint] = {"pid": pid, "p256dh": p256dh, "auth": auth}

    def subscribe(self, lobby: str, pid: str, endpoint: str, p256dh: str, auth: str) -> None:
        check_endpoint(endpoint)
        if len(unb64u(p256dh)) != 65 or len(unb64u(auth)) != 16:
            raise PushError("Bad subscription keys")
        self.store.save_push_sub(lobby, pid, endpoint, p256dh, auth)
        for subs in self.subs.values():            # a device follows one lobby: the one it joined last
            subs.pop(endpoint, None)
        self.subs.setdefault(lobby, {})[endpoint] = {"pid": pid, "p256dh": p256dh, "auth": auth}

    def unsubscribe(self, lobby: str, endpoint: str) -> None:
        self.store.delete_push_sub(endpoint)
        self.subs.get(lobby, {}).pop(endpoint, None)

    def due(self, game) -> bool:
        return bool(self.subs.get(game.id)) and len(game.log) > self.sent_upto.get(game.id, len(game.log))

    def mark(self, game) -> None:
        """Lines already in the log when the server starts (or a lobby gets its first subscriber) are old news."""
        self.sent_upto.setdefault(game.id, len(game.log))

    async def flush(self, game, awake: set[str]) -> None:
        start = self.sent_upto.get(game.id, len(game.log))
        entries = game.log[start:]
        self.sent_upto[game.id] = len(game.log)
        for endpoint, sub in list(self.subs.get(game.id, {}).items()):
            if sub["pid"] in awake:
                continue
            notice = notice_for(game, sub["pid"], entries)
            if notice:
                await self._send(game.id, endpoint, sub, notice)

    async def _send(self, lobby: str, endpoint: str, sub: dict, notice: dict) -> None:
        client = self.client = self.client or httpx.AsyncClient(timeout=10)
        try:
            body = encrypt(json.dumps(notice).encode(), sub["p256dh"], sub["auth"])
            res = await client.post(endpoint, content=body, headers={
                "Authorization": self.vapid.header(endpoint), "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream", "TTL": str(PUSH_TTL_S), "Urgency": "high"})
        except Exception as exc:  # noqa: BLE001 - one bad push must not stop the others
            log.warning("push to %s failed: %s", urlsplit(endpoint).hostname, exc)
            return
        if res.status_code in GONE:
            self.unsubscribe(lobby, endpoint)
        elif res.status_code >= 400:
            log.warning("push to %s refused: %s %s", urlsplit(endpoint).hostname, res.status_code, res.text[:200])
