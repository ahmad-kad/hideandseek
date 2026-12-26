"""Carving and partition tests on the real Caltrain corridor map, plus elevation.

Partition property, checked for every question in the catalog:
  * soundness: the region carved for the TRUE answer always contains the hider;
  * exclusivity: for two-way questions, the region for the OTHER answer does not contain
    the hider (except within a few metres of the dividing line).
"""
import datetime as dt
import io
import math
import random

import numpy as np
import pytest
from shapely.geometry import Point

from hideseek import gtfs
from hideseek import weather as wx
from hideseek.elevation import ElevationGrid, build_grid
from hideseek.engine import Game
from hideseek.geo import MAPS_DIR, load_map, map_exists
from hideseek.sim import Sim

REAL = map_exists("caltrain")
needs_real = pytest.mark.skipif(not REAL, reason="real map not built (python -m tools.make_caltrain)")
ZONE = 402.336  # ¼ mi


def new_game(map_id, preset="coalition", seed=3, **settings):
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=seed)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"map_id": map_id, "preset": preset, **settings}}, 0)
    g.handle(g.host_id, {"type": "add_bots", "per_team": 1}, 0)
    g.handle(g.host_id, {"type": "join_team", "team": None}, 0)
    g.handle(g.host_id, {"type": "start"}, 0)
    return g


def sample_hiders(snap, n, rng, radius=ZONE):
    """Random (point, station) pairs inside station zones and the play boundary."""
    out, sids = [], list(snap.stations)
    while len(out) < n:
        sid = rng.choice(sids)
        c = snap.station_pt[sid]
        a, r = rng.uniform(0, 2 * np.pi), radius * np.sqrt(rng.random())
        p = Point(c.x + r * np.cos(a), c.y + r * np.sin(a))
        if snap.boundary.contains(p):
            out.append((p, sid))
    return out


def _tests(c, clip):
    """Prepared (sound, other) membership tests for a constraint (geom, mode), clipped to the play area."""
    import shapely
    if c is None:
        return None
    g, mode = c
    g = g.intersection(clip) if mode == "in" else g.intersection(clip.buffer(10))
    grow, shrink = g.buffer(1), g.buffer(-5)
    grow_o, shrink_o = g.buffer(5), g.buffer(-1)
    for x in (grow, shrink, grow_o, shrink_o):
        shapely.prepare(x)
    if mode == "in":
        return (lambda p: grow.covers(p)), (lambda p: shrink.contains(p))
    return (lambda p: not shrink_o.contains(p)), (lambda p: not grow_o.covers(p))


def bumpy_weather(snap, n=7):
    """A made-up but uneven weather grid, so carves have real contours to follow."""
    w, s, e, nn = snap.weather_bounds()
    # each metric gets one of four shapes, scaled so its tie band is as wide as temperature's
    scale = {k: m.get("slack", 0.05) / 0.05 for k, m in wx.METRICS.items()}
    vals = {k: [round(scale[k] * (10 + 3 * math.sin(i * (1 + o % 4)) + 2 * math.cos(j * 1.3 + o % 4)), 3)
                for j in range(n) for i in range(n)]
            for o, k in enumerate(wx.METRICS)}
    return {"t": "test", "bounds": [w, s, e, nn], "nx": n, "ny": n, "values": vals}


def partition_check(snap, questions, seekers, hiders, rng):
    """Returns (unsound, not_exclusive, checked)."""
    unsound, overlap, checked = [], [], 0
    clip = snap.boundary.buffer(1000)
    weather = bumpy_weather(snap)
    for q in questions:
        for seeker in seekers:
            extra = {"weather": weather} if q.get("source") == "weather" else {}
            if q["category"] == "thermometer":
                extra["start"] = list(snap.ll(Point(seeker.x - 3000, seeker.y + 1500)))
            if q["category"] == "radar" and q.get("distance") is None:
                extra["distance"] = 5000
            outcomes = snap.outcomes(q, seeker, extra)
            tests = {val: _tests(snap.constraint(q, val, seeker, extra, ZONE), clip) for val, _ in outcomes}
            two_way = len(outcomes) == 2 and q["category"] != "tentacles"
            for hp, hs in hiders:
                ans = snap.answer(q, hp, seeker, {**extra, "hider_station": hs})["value"]
                if ans not in tests:
                    tests[ans] = _tests(snap.constraint(q, ans, seeker, extra, ZONE), clip)
                checked += 1
                t = tests[ans]
                if t is not None and not t[0](hp):
                    unsound.append((q["id"], ans))
                if two_way:
                    other = tests[next(v for v, _ in outcomes if v != ans)]
                    if other is not None and other[1](hp):
                        overlap.append((q["id"], ans))
    return unsound, overlap, checked


# ---------------------------------------------------------------- the real map itself
@needs_real
def test_real_map_contents():
    snap = load_map("caltrain")
    names = {s["name"] for s in snap.stations.values()}
    assert len(snap.stations) == 30
    assert {"San Francisco", "San Jose Diridon", "Palo Alto", "Gilroy", "Millbrae"} <= names
    assert {l["name"] for l in snap.lines.values()} >= {"Local Weekday", "Limited", "Express"}
    assert [r[1] for r in snap.admin["county"]] == ["San Francisco County", "San Mateo County", "Santa Clara County"]
    assert {p["iata"] for p in snap.pois["airport"]} == {"SFO", "SJC", "OAK"}
    # stations fall in the right real county
    cty = lambda n: snap.admin_at("county", snap.station_pt[next(k for k, s in snap.stations.items() if s["name"] == n)])[1]
    assert cty("Palo Alto") == "Santa Clara County"
    assert cty("Menlo Park") == "San Mateo County"
    assert cty("22nd Street") == "San Francisco County"
    assert cty("Gilroy") == "Santa Clara County"
    # coastline exists and Millbrae is much nearer the Bay shore than Morgan Hill
    shore = snap.measure_geom("coastline", None)
    d = lambda n: shore.distance(snap.station_pt[next(k for k, s in snap.stations.items() if s["name"] == n)])
    assert d("Millbrae") < 3000 < d("Morgan Hill")


@needs_real
def test_real_timetable():
    db = gtfs.open_db(MAPS_DIR / "caltrain.gtfs.sqlite")
    info = gtfs.summary(db)
    start, end = info["service_from"], info["service_to"]
    day = dt.date(2026, 12, 16)  # a Wednesday inside the feed's service period
    assert start <= day.isoformat().replace("-", "") <= end or start <= day.isoformat() <= end
    snap = load_map("caltrain")
    sj = next(k for k, s in snap.stations.items() if s["name"] == "San Jose Diridon")
    deps = gtfs.departures(db, sj, day, 7 * 60, limit=20)
    assert len(deps) >= 6
    assert all(7 * 60 <= d["min"] for d in deps) if deps and "min" in deps[0] else True


# ---------------------------------------------------------------- partitions on the real map
@needs_real
@pytest.mark.parametrize("units", ["us", "metric"])
def test_partition_every_question_real_map(units):
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=1)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"map_id": "caltrain", "units": units, "travel_mode": "transit"}}, 0)
    snap = g.snap
    rng = random.Random(11)
    qs = [q for q in g.catalog() if q["category"] != "photo"]
    assert {"matching.admin.county", "matching.admin.neighbourhood", "matching.airport", "measuring.coastline",
            "measuring.airport", "matching.transit_line", "matching.station_name_length"} <= {q["id"] for q in qs}
    seekers = [snap.station_pt[s] for s in rng.sample(list(snap.stations), 4)]
    hiders = sample_hiders(snap, 70, rng)
    unsound, overlap, checked = partition_check(snap, qs, seekers, hiders, rng)
    assert checked > 5000
    assert not unsound, unsound[:10]
    # Measuring carves are padded by distance/150 to stay sound after simplification and polygon
    # approximation, so a hider very near the dividing line can sit in both answers' areas.
    per_q = len(seekers) * len(hiders)
    from collections import Counter
    for qid, n in Counter(x[0] for x in overlap).items():
        # weather contours keep a band on both sides: the coarse grid is resampled before contouring
        allowed = 0.08 if qid.startswith("weather.") else 0.03
        assert (qid.startswith(("measuring.", "weather.")) or qid in ("matching.transit_line", "matching.station_name_length")) \
            and n <= allowed * per_q, (qid, n)


@needs_real
def test_partial_coverage_boundary_set():
    """Neighbourhoods only cover SF and San José: 'outside any' must behave like its own area."""
    snap = load_map("caltrain")
    q = {"id": "matching.admin.neighbourhood", "category": "matching", "kind": "admin", "layer": "neighbourhood"}
    pa = snap.station_pt[next(k for k, s in snap.stations.items() if s["name"] == "Palo Alto")]
    mv = snap.station_pt[next(k for k, s in snap.stations.items() if s["name"] == "Mountain View")]
    sf = snap.station_pt[next(k for k, s in snap.stations.items() if s["name"] == "San Francisco")]
    assert snap.admin_at("neighbourhood", pa)[0] is None
    assert snap.answer(q, pa, mv, {})["value"] == "yes"          # both outside: same "area"
    assert snap.answer(q, sf, mv, {})["value"] == "no"
    geom, mode = snap.constraint(q, "yes", mv, {}, ZONE)
    assert geom.covers(pa) and not geom.covers(sf)


# ---------------------------------------------------------------- full games on the real map
@needs_real
@pytest.mark.parametrize("preset,mode", [("coalition", "transit"), ("shared_pressure", "transit"),
                                         ("three_hunts", "transit"), ("coalition", "car")])
def test_full_game_real_map(preset, mode):
    g = new_game("caltrain", preset=preset, travel_mode=mode, seed=5)
    snap = g.snap
    violations, answered = [], []

    def exec_(pid, cmd, now):
        g.handle(pid, cmd, now)
        if cmd["type"] == "answer":
            r = g.round
            a = r.asks[cmd["ask"]]
            answered.append(a["qid"])
            hp = g.hider_point(r)
            base = g.base_region()
            region = snap.carve(base, r.carves[a["carve_key"]], g.zone_radius())
            if base.buffer(1).contains(hp) and not region.buffer(1).contains(hp):
                violations.append((a["qid"], a["answer"]))

    sim = Sim(g, seed=6, executor=exec_)
    t = 0
    while g.phase == "playing" and t < 3600 * 60:
        t += 30
        g.tick(t)
        sim.step(t)
    assert g.phase == "finished"
    assert len(answered) >= 8
    assert not violations, violations


@needs_real
def test_sped_up_bot_trail_follows_the_road(monkeypatch):
    """One 120 s tick on an L-shaped road lands on the far end, and the trail keeps the corner."""
    g = new_game("caltrain", travel_mode="car")
    snap, r = g.snap, g.round
    o = snap.pt(*r.hider_pos)
    road = [list(snap.ll(Point(o.x + 100 * i, o.y))) for i in range(11)]
    road += [list(snap.ll(Point(o.x + 1000, o.y + 100 * i))) for i in range(1, 11)]
    corner, end = road[10], road[-1]
    monkeypatch.setattr("hideseek.sim.fetch_road_route", lambda a, b, profile="driving": (road, [5.0] * 20))

    sim = Sim(g, seed=1)
    pos, arrived = sim._travel(r.hider, list(r.hider_pos), end, 20.0, 120.0, 10.0, {})

    assert arrived and pos == end
    trail = r.trails[r.hider]
    assert any(snap.pt(p[0], p[1]).distance(snap.pt(*corner)) < 5 for p in trail)
    assert len(trail) >= 10


# ---------------------------------------------------------------- elevation
def test_testville_has_elevation_and_sea_level_question():
    snap = load_map("testville")
    assert snap.elev is not None
    st = snap.layers_summary()["elevation"]
    assert st["min_m"] < 0 < 100 < st["max_m"]
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=1)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"map_id": "testville"}}, 0)
    q = next(q for q in g.catalog() if q["id"] == "measuring.sea_level")
    # mountains are higher than the harbour
    peak = snap.poi_pt["mountain"][-1]
    harbour = snap.station_pt[next(k for k, s in snap.stations.items() if s["name"] == "Old Harbour")]
    assert snap.elevation_at(peak) > snap.elevation_at(harbour) + 50
    assert snap.answer(q, harbour, peak, {})["value"] == "closer"
    assert "ft" in snap.describe_seeker_side(q, peak, "us")


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_sea_level_partition(seed):
    snap = load_map("testville")
    rng = random.Random(seed)
    q = {"id": "measuring.sea_level", "category": "measuring", "kind": "sea_level"}
    seekers = [snap.station_pt[s] for s in rng.sample(list(snap.stations), 5)]
    hiders = sample_hiders(snap, 120, rng, radius=402)
    unsound, overlap, checked = partition_check(snap, [q], seekers, hiders, rng)
    assert checked == 600
    assert not unsound, unsound
    # widened by one grid cell for safety, so a little overlap near the contour is expected; it must stay small
    assert len(overlap) <= checked * 0.05


def test_sea_level_region_shrinks_candidates():
    """The question is useful: on average each answer removes a real share of the map."""
    snap = load_map("testville")
    base = snap.candidate_region(402)
    shares = []
    for sid in list(snap.stations)[::6]:
        s = snap.station_pt[sid]
        for val in ("closer", "further"):
            g, _ = snap.constraint({"category": "measuring", "kind": "sea_level"}, val, s, {}, 402)
            shares.append(base.intersection(g).area / base.area)
    assert 0.25 < float(np.mean(shares)) < 0.75


def test_build_grid_from_terrarium_tiles():
    """Round-trip: encode a known surface as Terrarium PNG tiles and rebuild it."""
    from PIL import Image

    def true_z(lon, lat):
        return 50 + 400 * (lat - 37.30) + 300 * np.sin((lon + 122.0) * 40)

    z = 12

    def fetch(zz, x, y):
        n = 2 ** zz
        px = np.arange(256) + 0.5
        lon = (x + px / 256) / n * 360 - 180
        lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * (y + px / 256) / n))))
        LON, LAT = np.meshgrid(lon, lat)
        v = true_z(LON, LAT) + 32768
        r = np.floor(v / 256); gch = np.floor(v - r * 256); b = np.floor((v - r * 256 - gch) * 256)
        img = Image.fromarray(np.dstack([r, gch, b]).astype(np.uint8), "RGB")
        buf = io.BytesIO(); img.save(buf, "PNG"); return buf.getvalue()

    grid = build_grid([37.30, -122.05, 37.36, -121.97], fetch, zoom=z, step_m=60, log=lambda *_: None)
    errs = [abs(grid.at(lon, lat) - true_z(lon, lat)) for lon in np.linspace(-122.04, -121.98, 9)
            for lat in np.linspace(37.31, 37.35, 9)]
    assert max(errs) < 8, max(errs)   # within a z12 pixel (~30 m) of a steep synthetic slope
    p = MAPS_DIR.parent.parent / "tests" / "_tmp.elev.npz"
    grid.save(p)
    try:
        g2 = ElevationGrid.load(p)
        assert g2.at(-122.0, 37.33) == pytest.approx(grid.at(-122.0, 37.33))
    finally:
        p.unlink()
