"""Invite addresses: the host sees every way in, guests only the public one."""
import hashlib
import io
import socket
import tarfile
import time

import pytest
from fastapi.testclient import TestClient

import hideseek.server as srv
import start
from hideseek import access, hosting


@pytest.fixture(autouse=True)
def network(monkeypatch):
    monkeypatch.setattr(hosting, "IN_DOCKER", False)
    monkeypatch.setattr(hosting, "PUBLIC_URL", None)
    monkeypatch.setattr(hosting, "_share", hosting.Share())
    monkeypatch.setattr(hosting, "lan_ip", lambda: "192.168.1.20")
    monkeypatch.setattr(hosting, "tailscale_ip", lambda: None)


def links(client):
    return [(x["where"], x["url"]) for x in client.get("/api/invite-links").json()]


def test_private_addresses_go_only_to_the_host_computer(monkeypatch):
    client = TestClient(srv.app)
    wifi = ("Same Wi-Fi", f"http://192.168.1.20:{hosting.PORT}")
    assert links(client) == [wifi]
    monkeypatch.setattr(hosting, "PUBLIC_URL", "https://play.example")
    assert links(client) == [("Anywhere", "https://play.example"), wifi]
    monkeypatch.setattr(access, "LOOPBACK", set())
    assert links(client) == [("Anywhere", "https://play.example")]


def test_docker_does_not_offer_container_addresses(monkeypatch):
    monkeypatch.setattr(hosting, "IN_DOCKER", True)
    assert hosting.invite_links(is_host=True) == []


class Tunnel:
    """cloudflared: prints its address, then says when it works, then runs until stopped."""
    def __init__(self, lines, keep_open=True):
        self.running = keep_open
        self.stderr = self.read(lines)

    def read(self, lines):
        yield from lines
        while self.running:
            time.sleep(0.01)

    def terminate(self):
        self.running = False


def wait_for(state):
    for _ in range(200):
        if hosting.share_status()["state"] == state:
            return
        time.sleep(0.01)
    raise AssertionError(hosting.share_status())


URL_LINES = ["INF Requesting from https://api.trycloudflare.com\n", "INF |  https://blue-fox.trycloudflare.com  |\n"]


def test_the_host_can_share_and_stop_from_the_app(monkeypatch):
    lookups = iter([{}, {"Answer": [{}]}])
    monkeypatch.setattr(hosting.httpx, "get", lambda *a, **k: hosting.httpx.Response(200, json=next(lookups)))
    monkeypatch.setattr(hosting.time, "sleep", lambda s, real=time.sleep: real(min(s, 0.01)))
    tunnel = Tunnel([*URL_LINES, "INF Registered tunnel connection connIndex=0\n"])
    monkeypatch.setattr(hosting, "_cloudflared", lambda: "cloudflared")
    monkeypatch.setattr(hosting.subprocess, "Popen", lambda *a, **k: tunnel)
    client = TestClient(srv.app)
    assert client.post("/api/share").json()["state"] in ("starting", "on")
    wait_for("on")
    assert links(client)[0] == ("Anywhere", "https://blue-fox.trycloudflare.com")
    assert next(lookups, None) is None, "the link was offered before DNS knew it"
    assert client.delete("/api/share").json()["state"] == "off"
    assert not tunnel.running and links(client)[0][0] == "Same Wi-Fi"


def test_a_link_that_does_not_work_yet_is_not_offered(monkeypatch):
    monkeypatch.setattr(hosting, "_cloudflared", lambda: "cloudflared")
    monkeypatch.setattr(hosting.subprocess, "Popen", lambda *a, **k: Tunnel(URL_LINES, keep_open=False))
    hosting.start_sharing()
    wait_for("failed")
    assert hosting.public_url() is None and "internet" in hosting.share_status()["error"]


def test_guests_cannot_share(monkeypatch):
    monkeypatch.setattr(access, "LOOPBACK", set())
    client = TestClient(srv.app)
    assert [client.request(m, "/api/share").status_code for m in ("GET", "POST", "DELETE")] == [403] * 3


def test_the_sharing_tool_is_checked_before_it_is_kept(monkeypatch, tmp_path):
    box = io.BytesIO()
    with tarfile.open(fileobj=box, mode="w:gz") as tar:
        info = tarfile.TarInfo("cloudflared")
        info.size = 4
        tar.addfile(info, io.BytesIO(b"tool"))
    good = hashlib.sha256(box.getvalue()).hexdigest()
    monkeypatch.setattr(hosting, "TOOLS", tmp_path / "tools")
    monkeypatch.setattr(hosting.shutil, "which", lambda _: None)
    monkeypatch.setattr(hosting.httpx, "get", lambda url, **k: hosting.httpx.Response(
        200, content=box.getvalue(), request=hosting.httpx.Request("GET", url)))
    monkeypatch.setattr(hosting, "_asset", lambda: ("cloudflared-x.tgz", "0" * 64))
    with pytest.raises(hosting.ShareError, match="damaged"):
        hosting._cloudflared()
    assert not (tmp_path / "tools").exists()
    monkeypatch.setattr(hosting, "_asset", lambda: ("cloudflared-x.tgz", good))
    exe = hosting._cloudflared()
    assert open(exe, "rb").read() == b"tool"


def test_a_port_another_program_uses_is_skipped(monkeypatch):
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        other.bind(("127.0.0.1", 0))
        other.listen()
        busy = other.getsockname()[1]
        assert not start.is_free(busy) and not start.is_our_game(busy)
        monkeypatch.setattr(start, "PORTS", [busy, busy + 1])
        monkeypatch.setattr(start, "is_free", lambda p: p != busy)
        monkeypatch.delenv("PORT", raising=False)
        start.choose_port()
        assert start.os.environ["PORT"] == str(busy + 1)
        monkeypatch.delenv("PORT")
