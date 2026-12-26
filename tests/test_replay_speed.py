"""A sandbox game played at a fast clock must replay to the same state after a restart."""
from hideseek.engine import Game
from hideseek.hub import Clock, Hub, Lobby
from hideseek.store import Store


def _seeking_lobby(store: Store) -> Lobby:
    """Host on Red, a bot on Blue, Red seeking. The hiding order is shuffled, so try seeds."""
    for seed in range(50):
        lid = f"spd{seed:05d}"
        g = Game(lid, "t", "Host", sandbox=True, seed=seed)
        host = g.players[g.host_id]
        store.create_lobby(lid, g.name, host.name, host.token, True, seed, 0.0)
        lobby = Lobby(g, store, Clock(0.0, 1.0))
        lobby.execute(host.id, {"type": "update_settings", "settings": {"map_id": "testville", "teams": 2}}, 0.0)
        red = g.active_teams()[0]
        lobby.execute(host.id, {"type": "join_team", "team": red}, 1.0)
        lobby.execute(host.id, {"type": "add_bots", "per_team": 1}, 2.0)
        lobby.execute(host.id, {"type": "start", "force": True}, 3.0)
        if g.round.hider != red:
            return lobby
        store.delete(lid)
    raise AssertionError("no seed put the host on the seeking team")


def test_speed_change_replays_with_the_same_answer_deadlines(tmp_path):
    store = Store(str(tmp_path / "speed.db"))
    lobby = _seeking_lobby(store)
    g, host = lobby.game, lobby.game.host_id
    lobby.set_speed(30)
    store.save_clocks([(g.id, lobby.clock.now(), 30)])
    now = lobby.clock.now()
    lobby.execute(host, {"type": "admin_skip"}, now + 1)
    st = next(iter(g.snap.stations.values()))
    lobby.execute(host, {"type": "set_position", "lon": st["lon"], "lat": st["lat"]}, now + 2)
    qid = next(q["id"] for q in g.catalog() if q["category"] == "matching")
    lobby.execute(host, {"type": "ask", "qid": qid}, now + 3)
    live = {a["id"]: a["deadline"] for a in g.round.asks.values()}
    assert g.clock_speed == 30

    hub = Hub(store)
    hub.restore()
    replayed = hub.lobbies[g.id].game
    assert replayed.clock_speed == 30
    assert {a["id"]: a["deadline"] for a in replayed.round.asks.values()} == live


def test_only_the_sandbox_host_can_change_speed():
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=1)
    other = g.add_player("Guest")
    try:
        g.handle(other.id, {"type": "set_speed", "speed": 60}, 0)
    except Exception as e:  # noqa: BLE001
        assert "host" in str(e).lower()
    else:
        raise AssertionError("a guest changed the clock speed")


def test_clock_speed_stays_inside_the_sandbox_range():
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=1)
    try:
        g.handle(g.host_id, {"type": "set_speed", "speed": 10000}, 0)
    except Exception as e:  # noqa: BLE001
        assert "0.1" in str(e)
    else:
        raise AssertionError("an out-of-range clock speed was accepted")
    assert g.clock_speed == 1.0
