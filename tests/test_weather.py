import pytest

from hideseek import weather as wx
from hideseek.engine import GameError
from tests.test_engine import hider_pid, new_game, seeker_pid, to_seeking


def east_warmer_grid(snap, n=wx.GRID_N):
    """Temperature rising west to east; the other metrics rising north to south."""
    w, s, e, nn = snap.weather_bounds()
    vals = {"temperature": [10.0 + i for j in range(n) for i in range(n)]}
    for k in wx.METRICS:
        if k != "temperature":
            vals[k] = [20.0 + 5 * j for j in range(n) for i in range(n)]
    return {"t": "2026-12-19T02:45", "bounds": [w, s, e, nn], "nx": n, "ny": n, "values": vals}


def ask_weather(g, qid="weather.temperature", grid=None, t=None):
    t = t or to_seeking(g)
    g.handle(seeker_pid(g), {"type": "ask", "qid": qid, "weather": grid or east_warmer_grid(g.snap)}, t)
    return next(a for a in g.round.asks.values() if a["status"] == "open"), t


def test_catalog_lists_weather_questions_when_enabled():
    g = new_game(bots=False)
    ids = {q["id"] for q in g.catalog()}
    assert {f"weather.{k}" for k in wx.METRICS} <= ids
    assert all(q["category"] == "measuring" for q in g.catalog() if q.get("source") == "weather")
    g.handle(g.host_id, {"type": "update_settings", "settings": {"weather_questions": False}}, 0)
    assert not any(q.get("source") == "weather" for q in g.catalog())


def test_rules_3_games_keep_the_weather_category_and_four_metrics():
    from hideseek.engine import Game
    g = Game("abcdef13", "t", "Host", sandbox=True, seed=3, rules=3)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"map_id": "testville"}}, 0)
    wq = [q for q in g.catalog() if q.get("source") == "weather"]
    assert {q["kind"] for q in wq} == {"temperature", "wind", "humidity", "cloud"}
    assert {q["category"] for q in wq} == {"weather"}


def test_weather_ask_needs_a_grid():
    g = new_game()
    t = to_seeking(g)
    with pytest.raises(GameError, match="No weather reading"):
        g.handle(seeker_pid(g), {"type": "ask", "qid": "weather.temperature"}, t)


def test_answer_matches_the_carve():
    g = new_game()
    a, t = ask_weather(g)
    sug = g.suggested_answer(g.round, a)
    assert sug["value"] in ("warmer", "colder")
    g.handle(hider_pid(g), {"type": "answer", "ask": a["id"]}, t + 5)
    region = g.carved(g.round, a["carve_key"])
    # the hider's true spot always survives its own answer
    assert region.buffer(1).contains(g.snap.pt(*g.round.hider_pos))


def test_region_agrees_with_point_answers():
    g = new_game()
    snap = g.snap
    grid = east_warmer_grid(snap)
    seeker = snap.boundary.centroid
    q = {"category": "measuring", "source": "weather", "kind": "temperature"}
    xs, ys, pts = snap.sample_points(snap.boundary, n=300, seed=1)
    vals = snap.answer_many(q, xs, ys, pts, seeker, {"weather": grid})
    warm = snap.weather_region(grid, "temperature", seeker, "warmer")
    cold = snap.weather_region(grid, "temperature", seeker, "colder")
    for p, v in zip(pts, vals):
        assert (warm if v == "warmer" else cold).contains(p)


def test_replay_reads_the_frozen_grid():
    g = new_game()
    a, t = ask_weather(g)
    g.handle(hider_pid(g), {"type": "answer", "ask": a["id"]}, t + 5)
    assert a["extra"]["weather"]["t"] == "2026-12-19T02:45"
    assert a["answer"]["value"] in ("warmer", "colder")


def test_malformed_grid_is_refused():
    g = new_game()
    bad = east_warmer_grid(g.snap)
    bad["values"]["wind"] = bad["values"]["wind"][:3]
    t = to_seeking(g)
    with pytest.raises(GameError, match="Malformed"):
        g.handle(seeker_pid(g), {"type": "ask", "qid": "weather.wind", "weather": bad}, t)


def test_fetch_grid_parses_open_meteo_rows():
    def fake_get(url, params):
        n = len(params["latitude"].split(","))
        cur = {v: 12.5 for v in params["current"].split(",")}
        return [{"current": {"time": "2026-12-19T02:45", **cur}} for _ in range(n)]
    g = wx.fetch_grid((-122.0, 37.0, -121.5, 37.5), get=fake_get)
    assert g["nx"] == wx.GRID_N and len(g["values"]["temperature"]) == wx.GRID_N ** 2
    assert set(g["values"]) == set(wx.METRICS)
    assert wx.validate(g) is g


def test_air_quality_outage_only_drops_that_metric():
    def fake_get(url, params):
        if url == wx.AIR_QUALITY_URL:
            raise OSError("offline")
        n = len(params["latitude"].split(","))
        return [{"current": {"time": "t", **{v: 1.0 for v in params["current"].split(",")}}} for _ in range(n)]
    g = wx.fetch_grid((-122.0, 37.0, -121.5, 37.5), get=fake_get)
    assert "aqi" not in g["values"] and "temperature" in g["values"]
    with pytest.raises(wx.WeatherError):
        wx.validate(g, "aqi")


def test_a_grid_without_the_asked_metric_is_refused():
    g = new_game()
    grid = east_warmer_grid(g.snap)
    del grid["values"]["aqi"]
    t = to_seeking(g)
    with pytest.raises(GameError, match="No weather reading"):
        g.handle(seeker_pid(g), {"type": "ask", "qid": "weather.aqi", "weather": grid}, t)


def test_fetch_failure_is_a_weather_error():
    def broken(url, params):
        raise OSError("offline")
    with pytest.raises(wx.WeatherError, match="unavailable"):
        wx.fetch_grid((-122.0, 37.0, -121.5, 37.5), get=broken)


def test_cache_reuses_a_fresh_grid():
    calls = []

    def fetch(bounds):
        calls.append(bounds)
        return {"t": "x", "bounds": list(bounds), "nx": 2, "ny": 2,
                "values": {k: [1.0, 2.0, 3.0, 4.0] for k in wx.METRICS}}
    cache = wx.WeatherCache(fetch=fetch, ttl_s=60)
    b = (-122.0, 37.0, -121.5, 37.5)
    assert cache.grid("m", b) is cache.grid("m", b)
    assert len(calls) == 1


def test_units_format():
    assert wx.fmt_value("temperature", 10.0, "us") == "50°F"
    assert wx.fmt_value("temperature", 10.0, "metric") == "10.0°C"
    assert wx.fmt_value("wind", 16.09344, "us") == "10 mph"
    assert wx.fmt_value("humidity", 55.4, "us") == "55%"
    assert wx.fmt_value("pressure", 1013.0, "metric") == "1013 hPa"
    assert wx.fmt_value("aqi", 57.6, "us") == "AQI 58"


def test_preview_needs_a_grid_and_splits_the_map():
    g = new_game()
    to_seeking(g)
    pid = seeker_pid(g)
    pos = g.round.positions[g.round.seekers[0]]
    with pytest.raises(GameError):
        g.preview(pid, "weather.temperature", pos, {})
    pv = g.preview(pid, "weather.temperature", pos, {"weather": east_warmer_grid(g.snap)})
    assert [o["value"] for o in pv["outcomes"]] == ["warmer", "colder"]
    assert "Where you stand" in pv["seeker_side"]
