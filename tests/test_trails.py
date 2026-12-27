"""Route trails: spacing, the point cap, replay from the command log, who may see whose route, stats."""
from hideseek.hub import Hub
from hideseek.rules.positions import TRAIL_MAX_POINTS, TRAIL_STEP_M, _metres
from hideseek.store import Store
from tests.test_replay_speed import _seeking_lobby

DEG_LAT_M = 111_195.0   # metres per degree of latitude on the trail's sphere


def _walk(lobby, pid, start, steps, step_m, t0):
    """Walk north from `start` in `steps` moves of `step_m`; returns the clock after the last move."""
    for i in range(1, steps + 1):
        lobby.execute(pid, {"type": "set_position", "lon": start[0], "lat": start[1] + i * step_m / DEG_LAT_M}, t0 + i)
    return t0 + steps


def _started(tmp_path):
    store = Store(str(tmp_path / "trails.db"))
    lobby = _seeking_lobby(store)
    g = lobby.game
    lobby.execute(g.host_id, {"type": "admin_skip"}, lobby.clock.now() + 1)
    st = next(iter(g.snap.stations.values()))
    return store, lobby, g, (st["lon"], st["lat"])


def test_jitter_below_the_step_adds_no_points(tmp_path):
    _, lobby, g, start = _started(tmp_path)
    me = g.team_of(g.host_id)
    t = _walk(lobby, g.host_id, start, 1, TRAIL_STEP_M * 2, 100)
    n = len(g.round.trails[me])
    _walk(lobby, g.host_id, (start[0], start[1] + TRAIL_STEP_M * 2 / DEG_LAT_M), 5, TRAIL_STEP_M / 10, t)
    assert len(g.round.trails[me]) == n


def test_distance_sums_the_route(tmp_path):
    _, lobby, g, start = _started(tmp_path)
    me = g.team_of(g.host_id)
    lobby.execute(g.host_id, {"type": "set_position", "lon": start[0], "lat": start[1]}, 99)
    _walk(lobby, g.host_id, start, 10, 100.0, 100)
    stats = g.trail_stats(g.round, me, 111)
    assert abs(stats["m"] - 1000.0) < 5.0
    assert stats["s"] > 0


def test_point_cap_keeps_both_ends(tmp_path):
    _, lobby, g, start = _started(tmp_path)
    me = g.team_of(g.host_id)
    _walk(lobby, g.host_id, start, TRAIL_MAX_POINTS + 50, TRAIL_STEP_M * 1.5, 100)
    pts = g.round.trails[me]
    assert len(pts) <= TRAIL_MAX_POINTS
    assert _metres(pts[0], (start[0], start[1] + TRAIL_STEP_M * 1.5 / DEG_LAT_M)) < 1.0
    assert abs(pts[-1][1] - (start[1] + (TRAIL_MAX_POINTS + 50) * TRAIL_STEP_M * 1.5 / DEG_LAT_M)) < 1e-6


def test_trail_survives_a_restart(tmp_path):
    """Trail points must not be compacted away with quiet moves."""
    store, lobby, g, start = _started(tmp_path)
    _walk(lobby, g.host_id, start, 12, 60.0, 100)
    live = {t: list(p) for t, p in g.round.trails.items()}
    hub = Hub(store)
    hub.restore()
    assert hub.lobbies[g.id].game.round.trails == live


def test_seekers_never_see_the_hiders_route_mid_round(tmp_path):
    _, lobby, g, start = _started(tmp_path)
    r = g.round
    hider_pid = next(p.id for p in g.players.values() if g.team_of(p.id) == r.hider)
    _walk(lobby, hider_pid, start, 3, 80.0, 100)
    _walk(lobby, g.host_id, start, 3, 80.0, 200)
    seen = g.trails_for(g.host_id, 300)["teams"]
    assert r.hider not in seen and g.team_of(g.host_id) in seen
    assert g.team_of(g.host_id) in g.trails_for(hider_pid, 300)["teams"]

    lobby.execute(g.host_id, {"type": "end_game"}, 400)
    assert r.hider in g.trails_for(g.host_id, 401)["teams"]
    assert set(r.result["trails"]) == set(r.trails)
