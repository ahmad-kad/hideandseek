"""Someone's first try: one tap opens a game they can win alone, against a bot that says when it is found."""
import pytest
from fastapi.testclient import TestClient

import hideseek.server as srv
from hideseek import access
from hideseek.hub import Hub
from hideseek.store import Store


@pytest.fixture
def practice(tmp_path):
    hub = Hub(Store(tmp_path / "g.db"))
    lobby, host, _ = hub.create("First practice", "Pat", True, "practice")
    lobby.start_guided()
    return hub, lobby, host


def test_it_opens_at_the_first_decision(practice):
    _, lobby, host = practice
    g, r = lobby.game, lobby.game.round
    assert r.state == "seeking" and g.team_of(host) in r.matchups and len(r.matchups) == 1
    start = g.snap.pt(*r.positions[g.team_of(host)])
    assert start.distance(g.zone_center(r)) > g.zone_radius(), "standing still must not win"
    lobby.execute(host, {"type": "ask", "qid": "radar.custom", "distance": "1mi"})
    assert abs(lobby.clock.now() - r.seek_start_t) < 60


def test_walking_up_to_the_hider_wins(practice):
    _, lobby, host = practice
    g, r, now = lobby.game, lobby.game.round, lobby.clock.now()
    lon, lat = g.snap.ll(g.zone_center(r))
    for _ in range(60):
        now += 10
        lobby.execute(host, {"type": "set_position", "lon": lon, "lat": lat}, now)
        g.tick(now)
        lobby.sim.step(now)
        if r.state == "over":
            break
    assert r.state == "over"
    assert next(iter(r.matchups.values())).found


def test_it_survives_a_restart(practice, tmp_path):
    _, lobby, _ = practice
    again = Hub(Store(tmp_path / "g.db"))
    again.restore()
    g = again.lobbies[lobby.game.id].game
    assert g.round.state == "seeking" and g.round.commit == lobby.game.round.commit and g.order == lobby.game.order


def test_one_request_opens_it():
    access._hits.clear()
    seat = TestClient(srv.app).post("/api/lobbies", json={"host_name": "Pat", "guided": True}).json()
    assert srv.hub.find(seat["lobby"]).game.round.state == "seeking"
