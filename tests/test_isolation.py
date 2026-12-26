"""Guests can play. They cannot list join codes, read the command log, rewrite maps, or aim the server elsewhere."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import hideseek.server as srv
from hideseek import access
from hideseek.engine import GameError

from .test_engine import new_game

LOCAL, GATEWAY, REMOTE = "127.0.0.1", "172.17.0.1", "100.64.0.9"
TUNNEL = {"cf-connecting-ip": "203.0.113.9", "cf-ray": "test"}


@pytest.fixture
def client():
    access._hits.clear()
    return TestClient(srv.app)


def open_lobby(client, **body):
    res = client.post("/api/lobbies", json={"host_name": "Ana", "name": "Friday", "sandbox": True, **body})
    assert res.status_code == 200, res.text
    return res.json()


def request_from(host, headers=None, port=8000):
    return SimpleNamespace(client=SimpleNamespace(host=host), headers=headers or {}, scope={"server": ("0.0.0.0", port)})


def test_public_board_hides_join_secrets(client):
    body = open_lobby(client)
    assert len(body["code"]) == 8
    assert body["code"] != body["lobby"][:6].upper()

    board = client.get("/api/lobbies").json()
    assert all("code" not in row and "id" not in row for row in board)
    assert any(row["name"] == "Friday" for row in board)

    assert client.post(f"/api/lobbies/{body['lobby']}/join", json={"name": "Sam"}).status_code == 404
    joined = client.post(f"/api/lobbies/{body['code']}/join", json={"name": "Sam"})
    assert joined.status_code == 200, joined.text
    assert joined.json()["lobby"] == body["lobby"]


def test_export_needs_the_host_token_and_keeps_it_out_of_the_url(client):
    host = open_lobby(client)
    guest = client.post(f"/api/lobbies/{host['code']}/join", json={"name": "Sam"}).json()
    url = f"/api/lobbies/{host['code']}/export"
    assert client.get(url).status_code == 403
    assert client.get(url, params={"token": host["token"]}).status_code == 403
    assert client.get(url, headers={"X-Seat-Token": guest["token"]}).status_code == 403
    exported = client.get(url, headers={"X-Seat-Token": host["token"]})
    assert exported.status_code == 200, exported.text
    assert exported.json()["lobby"]["code"] == host["code"]
    assert guest["token"] not in exported.text


@pytest.mark.parametrize("host,headers,port,allowed", [
    (LOCAL, {}, 8000, True),
    (LOCAL, {"origin": "http://localhost:5173"}, 8000, True),
    (LOCAL, {"origin": "https://evil.example"}, 8000, False),      # a page open in the host's browser
    (LOCAL, {"origin": "null"}, 8000, False),
    (LOCAL, TUNNEL, 8000, False),
    (REMOTE, {}, 8000, False),
    (REMOTE, {"x-hideseek-admin": "wrong"}, 8000, False),
    (REMOTE, {"x-hideseek-admin": "s3cret"}, 8000, True),
    (GATEWAY, {}, 8000, False),                                    # Docker: the published game port
    (GATEWAY, {}, 8001, True),                                     # Docker: the host-only port
    (GATEWAY, TUNNEL, 8001, False),
])
def test_only_the_host_computer_changes_maps(monkeypatch, host, headers, port, allowed):
    monkeypatch.setenv("HIDESEEK_ADMIN_PORT", "8001")
    monkeypatch.setenv("HIDESEEK_ADMIN", "s3cret")
    request = request_from(host, headers, port)
    assert access.is_host(request) is allowed
    if not allowed:
        with pytest.raises(HTTPException) as refused:
            access.require_host(request)
        assert refused.value.status_code == 403


def test_every_map_change_is_host_only(client, monkeypatch):
    """Walks the routes, so a new editing endpoint can't be added without the check."""
    monkeypatch.setattr(access, "LOOPBACK", set())
    edits = [(m, r.path) for r in srv.app.routes if r.path.startswith("/api/maps")
             for m in r.methods if m not in ("GET", "HEAD")]
    assert len(edits) == 5
    for method, path in edits:
        url = path.format(preset="x", map_id="testville", key="x")
        assert client.request(method, url, json={}).status_code == 403, (method, path)


def test_tunnel_guests_are_rate_limited_apart(client):
    assert access.client_ip(request_from(LOCAL, TUNNEL)) == "203.0.113.9"
    codes = [client.post("/api/lobbies/NOPE/join", json={"name": "x"}).status_code for _ in range(21)]
    assert codes == [404] * 20 + [429]
    assert client.post("/api/lobbies/NOPE/join", json={"name": "x"}, headers=TUNNEL).status_code == 404


def test_guest_uploads_are_capped_and_headers_set(client, monkeypatch):
    monkeypatch.setattr(access, "LOOPBACK", set())
    big = client.post("/api/lobbies", json={"host_name": "x" * (access.GUEST_BODY_BYTES + 1)})
    assert big.status_code == 413
    assert client.get("/api/health").headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("hooks", [{"announce": "http://169.254.169.254/latest"}, {"red": "https://discord.com.evil.example/api/webhooks/1"},
                                   {"announce": "https://discord.com@localhost/api/webhooks/1"}, {"nobody": "https://discord.com/api/webhooks/1/x"}, ["x"]])
def test_webhooks_only_reach_discord(hooks):
    g = new_game(bots=False)
    with pytest.raises(GameError):
        g.handle(g.host_id, {"type": "update_settings", "settings": {"webhooks": hooks}}, 0)
    ok = {"announce": "https://discord.com/api/webhooks/1/abc"}
    g.handle(g.host_id, {"type": "update_settings", "settings": {"webhooks": {**ok, "red": ""}}}, 0)
    assert g.settings["webhooks"] == ok


def test_websocket_token_stays_out_of_the_url(client):
    seat = open_lobby(client)
    with client.websocket_connect(f"/ws/{seat['lobby']}") as ws:
        ws.send_json({"type": "auth", "token": seat["token"], "visible": True})
        assert ws.receive_json()["type"] == "state"
    for url, hello in ((f"/ws/{seat['lobby']}?token={seat['token']}", {"type": "visibility"}),
                       (f"/ws/{seat['lobby']}", {"type": "auth", "token": "wrong"}),
                       ("/ws/nowhere", {"type": "auth", "token": seat["token"]})):
        with client.websocket_connect(url) as ws:
            ws.send_json(hello)
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == srv.WS_REFUSED


@pytest.mark.parametrize("bad", ['{"type":"cmd","id":1,"cmd":{"type":"set_position","lon":NaN,"lat":1}}',
                                 '{"type":"cmd","id":1,"cmd":{"type":"set_position","lon":1e999,"lat":1}}',
                                 '[1]', 'not json', '{"type":"cmd","id":1,"cmd":null}', '{"type":"cmd","id":1,"cmd":{"type":"_join"}}'])
def test_a_bad_message_is_refused_without_dropping_the_player(client, bad):
    seat = open_lobby(client)
    with client.websocket_connect(f"/ws/{seat['lobby']}") as ws:
        ws.send_json({"type": "auth", "token": seat["token"]})
        ws.receive_json()
        ws.send_text(bad)
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "cmd", "id": 2, "cmd": {"type": "join_team", "team": "red"}})
        assert ws.receive_json() == {"type": "ok", "id": 2}


@pytest.mark.parametrize("path", ["/../hideseek/server.py", "/%2e%2e/hideseek/server.py", "/%2e%2e/%2e%2e/hideseek.db"])
def test_spa_does_not_serve_files_outside_the_web_build(client, path):
    assert client.get(path).text == client.get("/").text
