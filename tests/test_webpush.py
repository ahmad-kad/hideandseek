"""Web Push: payload encryption against RFC 8291's test vector, VAPID signing, and who gets notified."""
import asyncio
import json
import struct

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from hideseek.store import Store
from hideseek.webpush import PushError, PushNotifier, Vapid, _hkdf, b64u, check_endpoint, encrypt, notice_for, unb64u

from .test_engine import hider_pid, new_game, seeker_pid, to_seeking

# RFC 8291 Appendix A
RFC_PLAINTEXT = "When I grow up, I want to be a watermelon"
RFC_AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
RFC_UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
RFC_UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
RFC_AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
RFC_SALT = "DGv6ra1nlYgDCS1FRnbzlw"
RFC_BODY = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_y"
            "l95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def _private(b64: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(unb64u(b64), "big"), ec.SECP256R1())


def _decrypt(body: bytes, ua_key: ec.EllipticCurvePrivateKey, auth: bytes) -> bytes:
    """What the browser does with a push (RFC 8291 section 3.4, receiving side)."""
    salt, (rs, idlen) = body[:16], struct.unpack("!IB", body[16:21])
    as_public = body[21:21 + idlen]
    ua_public = ua_key.public_key().public_bytes(*_X962)
    shared = ua_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
    ikm = _hkdf(auth, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    plain = AESGCM(cek).decrypt(nonce, body[21 + idlen:], None)
    assert plain.endswith(b"\x02") and rs == 4096
    return plain[:-1]


from cryptography.hazmat.primitives import serialization  # noqa: E402

_X962 = (serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def test_encryption_matches_the_rfc_8291_test_vector():
    body = encrypt(RFC_PLAINTEXT.encode(), RFC_UA_PUBLIC, RFC_AUTH, salt=unb64u(RFC_SALT), server_key=_private(RFC_AS_PRIVATE))
    assert b64u(body) == RFC_BODY


def test_a_browser_can_decrypt_what_the_server_sends():
    ua = ec.generate_private_key(ec.SECP256R1())
    auth = b"0123456789abcdef"
    body = encrypt(b'{"body": "New question"}', b64u(ua.public_key().public_bytes(*_X962)), b64u(auth))
    assert _decrypt(body, ua, auth) == b'{"body": "New question"}'
    assert _decrypt(unb64u(RFC_BODY), _private(RFC_UA_PRIVATE), unb64u(RFC_AUTH)) == RFC_PLAINTEXT.encode()


def test_vapid_token_is_signed_by_the_server_key_for_the_push_service_origin(tmp_path):
    vapid = Vapid(tmp_path / ".vapid.pem")
    header = vapid.header("https://fcm.googleapis.com/fcm/send/abc", now=1_000_000)
    token, key = header.removeprefix("vapid t=").split(", k=")
    head, claims, sig = token.split(".")
    assert json.loads(unb64u(claims)) == {"aud": "https://fcm.googleapis.com", "exp": 1_000_000 + 12 * 3600,
                                         "sub": json.loads(unb64u(claims))["sub"]}
    raw = unb64u(sig)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64u(key))
    public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                  f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    assert Vapid(tmp_path / ".vapid.pem").public_key == key      # the key file is reused, not regenerated


@pytest.mark.parametrize("url", ["https://fcm.googleapis.com/fcm/send/x", "https://web.push.apple.com/abc",
                                 "https://updates.push.services.mozilla.com/wpush/v2/x"])
def test_real_push_services_are_accepted(url):
    assert check_endpoint(url) == url


@pytest.mark.parametrize("url", ["http://fcm.googleapis.com/x", "https://evil.example/x", "https://fcm.googleapis.com.evil.example/x",
                                 "https://localhost/x", "https://169.254.169.254/latest"])
def test_anything_else_is_refused_so_the_server_cannot_be_aimed_at_other_hosts(url):
    with pytest.raises(PushError):
        check_endpoint(url)


def test_the_hider_hears_about_questions_and_seekers_about_answers():
    g = new_game()
    to_seeking(g)
    hider, seeker = hider_pid(g), seeker_pid(g)
    seekers = list(g.round.seekers)
    question = {"t": 1, "text": "Radar 1 mi?", "kind": "question", "vis": [g.round.hider] + seekers}
    answer = {"t": 2, "text": "Hit", "kind": "answer", "vis": [g.round.hider] + seekers}
    assert notice_for(g, hider, [question])["body"] == "Radar 1 mi?"
    assert notice_for(g, seeker, [question]) is None
    assert notice_for(g, seeker, [answer])["body"] == "Hit"
    private = {"t": 3, "text": "Curse on another team", "kind": "curse", "vis": [g.round.hider, "nobody"]}
    assert notice_for(g, seeker, [private]) is None
    assert notice_for(g, seeker, [answer, dict(answer, text="Miss")])["body"] == "Miss (+1 more)"


class _FakeClient:
    def __init__(self, status=201):
        self.status, self.posts = status, []

    async def post(self, url, content, headers):
        self.posts.append((url, headers))
        return type("Res", (), {"status_code": self.status, "text": ""})()


def _subscribed(tmp_path, g, pid, status=201):
    client = _FakeClient(status)
    pusher = PushNotifier(Store(str(tmp_path / "t.db")), key_path=tmp_path / ".vapid.pem", client=client)
    ua = ec.generate_private_key(ec.SECP256R1())
    pusher.subscribe(g.id, pid, "https://fcm.googleapis.com/fcm/send/dev1", b64u(ua.public_key().public_bytes(*_X962)),
                     b64u(b"0123456789abcdef"))
    pusher.mark(g)
    return pusher, client


def test_new_questions_reach_the_hider_unless_their_app_is_in_front(tmp_path):
    g = new_game()
    t = to_seeking(g)
    hider = hider_pid(g)
    pusher, client = _subscribed(tmp_path, g, hider)
    g.handle(seeker_pid(g), {"type": "ask", "qid": "radar.1609"}, t)
    assert pusher.due(g)
    asyncio.run(pusher.flush(g, awake={hider}))
    assert client.posts == [] and not pusher.due(g)
    first = next(a for a in g.round.asks.values() if a["status"] == "open")
    g.handle(hider, {"type": "answer", "ask": first["id"]}, t + 5)
    g.handle(seeker_pid(g), {"type": "ask", "qid": "radar.1609"}, t + 10)
    asyncio.run(pusher.flush(g, awake=set()))
    assert len(client.posts) == 1 and client.posts[0][1]["Content-Encoding"] == "aes128gcm"


def test_a_subscription_the_push_service_reports_gone_is_dropped(tmp_path):
    g = new_game()
    t = to_seeking(g)
    hider = hider_pid(g)
    pusher, _ = _subscribed(tmp_path, g, hider, status=410)
    g.handle(seeker_pid(g), {"type": "ask", "qid": "radar.1609"}, t)
    asyncio.run(pusher.flush(g, awake=set()))
    assert not pusher.subs[g.id]
    assert Store(str(tmp_path / "t.db")).push_subs() == []
