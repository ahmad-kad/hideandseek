"""Live updates: patches add up to the whole view, and one slow phone or broken save hurts nobody else."""
import asyncio
import json
import sqlite3
import stat
import time

import pytest
from fastapi.testclient import TestClient

import hideseek.server as srv
from hideseek import access
from hideseek.hub import Hub
from hideseek.live import Seat
from hideseek.store import Store
from hideseek.views import view_for


def practice(hub) -> tuple:
    lobby, host, token = hub.create("Test", "Ana", sandbox=True)
    lobby.execute(host, {"type": "update_settings", "settings": {"map_id": "testville"}})
    lobby.execute(host, {"type": "add_bots"})
    lobby.execute(host, {"type": "start", "force": True})
    return lobby, host, token


def merge(view: dict, patch: dict) -> dict:
    """What `applyPatch` in web/src/api.ts does."""
    out = {**view, **patch["view"]}
    if view.get("round"):
        out["round"] = {**view["round"], **patch["round"], "regions": {**view["round"]["regions"], **patch["regions"]}}
    return out


class Phone:
    def __init__(self, stall=False):
        self.got, self.stall, self.closed = [], stall, False

    async def send_text(self, text):
        if self.stall:
            await asyncio.sleep(3600)
        self.got.append(json.loads(text))

    async def close(self, code):
        self.closed = True


def test_patches_add_up_to_the_whole_view(tmp_path):
    hub = Hub(Store(tmp_path / "g.db"))
    lobby, host, _ = practice(hub)
    g, phone = lobby.game, Phone()
    seat = Seat(phone, host, visible=True, patches=True)

    async def play():
        view, sizes, now = None, {"state": [], "patch": []}, 0.0
        for beat in range(300):
            now += 60
            lobby.clock.now = lambda now=now: now
            hub._tick(lobby)
            if beat % 40 == 20:                                     # looking through another seat mid-game
                seat.view_as = list(g.players)[beat // 40 % len(g.players)]
            assert await seat.update(lobby, force=True)
            msg = phone.got.pop()
            sizes[msg["type"]].append(len(json.dumps(msg)))
            view = msg["view"] if msg["type"] == "state" else merge(view, msg)
            whole = json.loads(json.dumps(view_for(g, seat.view_as, now)))
            assert view == {**whole, "real_pid": host, "speed": lobby.clock.speed}
        return sizes
    sizes = asyncio.run(play())
    assert len(sizes["patch"]) > 5 * len(sizes["state"])
    assert sum(sizes["patch"]) / len(sizes["patch"]) < sum(sizes["state"]) / len(sizes["state"]) / 2


def test_an_app_from_before_patches_gets_whole_views(tmp_path):
    lobby, host, _ = practice(Hub(Store(tmp_path / "g.db")))
    phone = Phone()
    seat = Seat(phone, host, visible=True, patches=False)

    async def twice():
        await seat.update(lobby, True)
        await seat.update(lobby, True)
    asyncio.run(twice())
    assert [m["type"] for m in phone.got] == ["state", "state"]


def test_a_stalled_phone_holds_up_nobody_and_is_dropped(tmp_path, monkeypatch):
    monkeypatch.setattr("hideseek.live.SEND_TIMEOUT_S", 0.3)
    hub = Hub(Store(tmp_path / "g.db"))
    lobby, host, _ = practice(hub)
    good, stuck = Phone(), Phone(stall=True)

    async def run():
        for p in (stuck, good):
            lobby.sockets[p] = Seat(p, host, visible=True, patches=True)
        t = time.monotonic()
        hub.push(lobby, force=True)
        while not good.got:
            await asyncio.sleep(0.005)
        first = time.monotonic() - t
        await asyncio.gather(*hub.tasks)
        return first
    assert asyncio.run(run()) < 0.25
    assert stuck.closed and list(lobby.sockets) == [good]


def test_an_update_that_comes_due_during_a_send_is_not_lost(tmp_path):
    hub = Hub(Store(tmp_path / "g.db"))
    lobby, host, _ = hub.create("Test", "Ana", sandbox=True)

    class Slow(Phone):
        async def send_text(self, text):
            await asyncio.sleep(0.05)
            await super().send_text(text)

    phone = Slow()

    async def run():
        lobby.sockets[phone] = Seat(phone, host, visible=True, patches=True)
        hub.push(lobby, force=True)
        await asyncio.sleep(0.03)
        lobby.execute(host, {"type": "update_settings", "settings": {"size": "large"}})
        hub.push(lobby)
        await asyncio.gather(*hub.tasks)
    asyncio.run(run())
    first, second = phone.got
    assert first["view"]["settings"]["size"] == "medium" and second["view"]["settings"]["size"] == "large"


def test_a_save_that_cannot_be_replayed_does_not_stop_the_others(tmp_path):
    path = tmp_path / "g.db"
    hub = Hub(Store(path))
    broken, good = [practice(hub)[0].game.id for _ in range(2)]
    odd = hub.create("Odd", "Ana", sandbox=True)[0].game
    db = sqlite3.connect(path)
    db.execute("UPDATE commands SET cmd='not json' WHERE lobby=? AND seq=1", (broken,))
    db.execute("INSERT INTO commands VALUES (?,99,0,?,?)", (odd.id, odd.host_id, '{"type":"set_position","lon":{},"lat":[]}'))
    db.commit()
    again = Hub(Store(path))
    again.restore()
    assert set(again.lobbies) == {good, odd.id}
    assert broken in {row[0] for row in again.store.lobbies()}, "kept, so it can still be looked into"


def test_the_saved_games_are_private_to_their_owner(tmp_path):
    Store(tmp_path / "g.db")
    assert stat.S_IMODE((tmp_path / "g.db").stat().st_mode) == 0o600


def test_the_page_may_only_run_its_own_code():
    client = TestClient(srv.app)
    page = client.get("/")
    policy = page.headers["content-security-policy"]
    assert "script-src 'self';" in policy and "frame-ancestors 'none'" in policy
    script = client.get(page.text.split('src="')[1].split('"')[0])
    assert script.headers["content-type"].startswith("text/javascript") and "immutable" in script.headers["cache-control"]
    for sneaky in ("/assets/..%2f..%2f..%2fpyproject.toml", "/..%2f..%2fpyproject.toml"):
        assert client.get(sneaky).text == page.text
    assert client.get("/assets/nope.js").status_code == 404


def test_a_lobby_has_a_limit_on_people(monkeypatch):
    access._hits.clear()
    monkeypatch.setattr("hideseek.hub.MAX_PEOPLE", 2)
    client = TestClient(srv.app)
    code = client.post("/api/lobbies", json={"host_name": "Ana"}).json()["code"]
    assert client.post(f"/api/lobbies/{code}/join", json={"name": "Bo"}).status_code == 200
    full = client.post(f"/api/lobbies/{code}/join", json={"name": "Cy"})
    assert full.status_code == 400 and "full" in full.json()["detail"]


def test_a_phone_that_leaves_mid_reply_is_not_an_error():
    class Gone:
        async def send_json(self, _):
            raise RuntimeError("closed")
    with pytest.raises(srv.WebSocketDisconnect):
        asyncio.run(srv._reply(Gone(), {}))
