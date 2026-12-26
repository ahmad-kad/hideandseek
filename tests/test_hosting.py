"""Invite addresses: the host sees every way in, guests only the public one."""
import io

import pytest
from fastapi.testclient import TestClient

import hideseek.server as srv
from hideseek import access, hosting


@pytest.fixture(autouse=True)
def network(monkeypatch):
    monkeypatch.setattr(hosting, "IN_DOCKER", False)
    monkeypatch.setattr(hosting, "PUBLIC_URL", None)
    monkeypatch.setattr(hosting, "_tunnel_url", None)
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


def test_tunnel_link_is_read_from_cloudflared(monkeypatch):
    class Proc:
        stderr = io.StringIO("INF Requesting from https://api.trycloudflare.com\nINF |  https://blue-fox.trycloudflare.com  |\n")
    seen = []
    monkeypatch.setattr(hosting.shutil, "which", lambda _: "/bin/cloudflared")
    monkeypatch.setattr(hosting.subprocess, "Popen", lambda *a, **k: Proc)
    monkeypatch.setattr("builtins.print", lambda *a, **k: seen.append(a[0]))
    hosting.open_tunnel()
    for t in hosting.threading.enumerate():
        if t is not hosting.threading.current_thread() and t.daemon and "watch" in t.name:
            t.join(2)
    assert "https://blue-fox.trycloudflare.com" in seen[0]
    assert "closed" in seen[1] and hosting.public_url() is None


def test_missing_cloudflared_says_how_to_get_it(monkeypatch):
    monkeypatch.setattr(hosting.shutil, "which", lambda _: None)
    with pytest.raises(SystemExit, match="cloudflared"):
        hosting.open_tunnel()
