"""Guests can play. They cannot list join codes, read the command log, or rewrite maps."""
from types import SimpleNamespace

from fastapi import HTTPException
from fastapi.testclient import TestClient

import hideseek.server as srv


def test_public_board_hides_join_secrets():
    client = TestClient(srv.app)
    created = client.post("/api/lobbies", json={"host_name": "Ana", "name": "Friday", "sandbox": True})
    assert created.status_code == 200, created.text
    body = created.json()
    assert len(body["code"]) == 8
    assert body["code"] != body["lobby"][:6].upper()

    board = client.get("/api/lobbies").json()
    assert board
    assert all("code" not in row and "id" not in row for row in board)
    assert any(row["name"] == "Friday" for row in board)

    assert client.post(f"/api/lobbies/{body['lobby']}/join", json={"name": "Sam"}).status_code == 404
    joined = client.post(f"/api/lobbies/{body['code']}/join", json={"name": "Sam"})
    assert joined.status_code == 200, joined.text
    assert joined.json()["lobby"] == body["lobby"]


def test_export_needs_the_host_token():
    client = TestClient(srv.app)
    created = client.post("/api/lobbies", json={"host_name": "Ana", "name": "Export", "sandbox": True}).json()
    guest = client.post(f"/api/lobbies/{created['code']}/join", json={"name": "Sam"}).json()

    assert client.get(f"/api/lobbies/{created['code']}/export").status_code == 403
    assert client.get(f"/api/lobbies/{created['code']}/export", params={"token": guest["token"]}).status_code == 403
    exported = client.get(f"/api/lobbies/{created['code']}/export", params={"token": created["token"]})
    assert exported.status_code == 200, exported.text
    assert exported.json()["lobby"]["code"] == created["code"]


def test_remote_clients_cannot_change_maps():
    remote = SimpleNamespace(client=SimpleNamespace(host="100.64.0.9"), headers={})
    try:
        srv.require_host(remote)
        raise AssertionError("remote map edit was allowed")
    except HTTPException as exc:
        assert exc.status_code == 403

    local = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
    srv.require_host(local)

    tunneled = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"),
                               headers={"cf-connecting-ip": "203.0.113.9", "cf-ray": "test"})
    try:
        srv.require_host(tunneled)
        raise AssertionError("tunnel map edit was allowed")
    except HTTPException as exc:
        assert exc.status_code == 403
    assert srv._client_ip(tunneled) == "203.0.113.9"


def test_docker_admin_port_is_the_host_computer(monkeypatch):
    monkeypatch.setenv("HIDESEEK_ADMIN_PORT", "8001")
    monkeypatch.setenv("PORT", "8000")
    gateway = SimpleNamespace(host="172.17.0.1")

    public = SimpleNamespace(client=gateway, headers={}, scope={"server": ("0.0.0.0", 8000)})
    try:
        srv.require_host(public)
        raise AssertionError("published game port was allowed to change maps")
    except HTTPException as exc:
        assert exc.status_code == 403

    admin = SimpleNamespace(client=gateway, headers={}, scope={"server": ("0.0.0.0", 8001)})
    srv.require_host(admin)

    tunneled = SimpleNamespace(client=gateway, headers={"cf-ray": "test"}, scope={"server": ("0.0.0.0", 8001)})
    try:
        srv.require_host(tunneled)
        raise AssertionError("tunnel reached the admin port")
    except HTTPException as exc:
        assert exc.status_code == 403


def test_websocket_token_stays_out_of_the_url():
    client = TestClient(srv.app)
    created = client.post("/api/lobbies", json={"host_name": "Ana", "name": "Socket", "sandbox": True}).json()
    with client.websocket_connect(f"/ws/{created['lobby']}") as ws:
        ws.send_json({"type": "auth", "token": created["token"], "visible": True})
        msg = ws.receive_json()
        assert msg["type"] == "state"
    with client.websocket_connect(f"/ws/{created['lobby']}?token={created['token']}") as ws:
        ws.send_json({"type": "visibility", "visible": True})
        closed = False
        try:
            ws.receive_json()
        except Exception:
            closed = True
        assert closed


def test_spa_does_not_serve_files_outside_the_web_build():
    client = TestClient(srv.app)
    leaked = client.get("/../hideseek/server.py")
    assert "def api_export" not in leaked.text
    encoded = client.get("/%2e%2e/hideseek/server.py")
    assert "def api_export" not in encoded.text
