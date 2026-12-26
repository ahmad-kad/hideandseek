"""The real San José map: contents checked against known facts, carving tested on every question,
full games, timetables, elevation, and the card maker on real campus outlines."""
import datetime as dt
import json
import random
from collections import Counter
from pathlib import Path

import pytest
from shapely.geometry import shape
from shapely.ops import unary_union

from hideseek import gtfs
from hideseek.engine import TRAVEL_MODES, Game
from hideseek.geo import MAPS_DIR, Snapshot, load_map, map_exists
from hideseek.poi import pipeline, sources
from tests.test_real_map import partition_check, sample_hiders, new_game
from hideseek.sim import Sim

pytestmark = pytest.mark.skipif(not map_exists("san_jose"), reason="python -m tools.make_san_jose")
WEEKDAY = dt.date(2026, 12, 16)     # inside every feed's service period


@pytest.fixture(scope="module")
def rail():
    return load_map("san_jose").view(TRAVEL_MODES["transit"]["stations"])


def sid(snap, name, agency=None):
    hits = [k for k, s in snap.stations.items() if s["name"] == name
            and (agency is None or any(snap.lines[l]["agency"] == agency for l in snap.station_lines[k]))]
    assert hits, name
    return hits[0]


# ---------------------------------------------------------------- what's on the map
def test_three_rail_systems(rail):
    agencies = Counter(l["agency"] for l in rail.lines.values())
    assert set(agencies) == {"vta", "caltrain", "bart"}
    assert {"Blue Line", "Green Line", "Orange Line"} <= {l["name"] for l in rail.lines.values()}
    names = {s["name"] for s in rail.stations.values()}
    assert {"San Jose Diridon", "Tamien", "Milpitas", "Berryessa / North San Jose", "Mountain View", "Winchester",
            "Santa Teresa", "Alum Rock", "Convention Center", "Metro/Airport", "Great Mall"} <= names
    assert 60 <= len(rail.stations) <= 80
    assert not [n for n in names if "NOT A PUBLIC" in n.upper() or "(Bay" in n]
    assert not [l for l in rail.lines.values() if l["name"].startswith(("Event", "Holly"))]
    # light rail stops at Diridon merge with Caltrain's station there
    d = sid(rail, "San Jose Diridon")
    assert {rail.lines[l]["agency"] for l in rail.station_lines[d]} >= {"caltrain", "vta"}


def test_known_places_land_in_the_right_areas(rail):
    at = lambda name, lvl, agency=None: rail.admin_at(lvl, rail.station_pt[sid(rail, name, agency)])[1]
    assert at("San Jose Diridon", "city") == "San Jose"
    # The station's postal ZIP is 95110; its rail stop sits on the edge of Census ZIP area 95126.
    assert at("San Jose Diridon", "zip") in ("95110", "95126")
    assert at("San Jose Diridon", "elementary_district") == "San Jose Unified School District"
    assert at("Mountain View", "city", "caltrain") == "Mountain View"
    assert at("Milpitas", "city", "bart") == "Milpitas"
    assert at("Winchester", "city") == "Campbell"
    assert at("Lawrence", "city", "caltrain") in ("Santa Clara", "Sunnyvale")
    s = load_map("san_jose")
    assert len(s.admin["zip"]) >= 40 and len(s.admin["tract"]) >= 300
    assert {"congressional", "state_senate", "state_assembly", "elementary_district", "high_school_district"} <= set(s.admin)


@pytest.mark.parametrize("level,min_cover", [("elementary_district", 0.97), ("high_school_district", 0.97),
                                             ("zip", 0.97), ("tract", 0.97), ("congressional", 0.99)])
def test_boundary_sets_cover_the_map(level, min_cover):
    s = load_map("san_jose")
    covered = unary_union([p for _, _, p in s.admin[level]]).intersection(s.boundary).area
    assert covered / s.boundary.area >= min_cover


def test_water_creeks_and_elevation(rail):
    s = load_map("san_jose")
    shore = s.measure_geom("coastline", None)
    river = s.measure_geom("river", None)
    pt = lambda n, a=None: rail.station_pt[sid(rail, n, a)]
    assert shore.distance(pt("Baypointe")) < shore.distance(pt("Santa Teresa")) - 10_000
    assert river.distance(pt("San Jose Diridon")) < 1_000            # the Guadalupe River runs past it
    assert len(s.water) >= 20
    z = lambda n, a=None: s.elevation_at(pt(n, a))
    assert 10 < z("San Jose Diridon") < 50
    assert z("Santa Teresa") > z("Baypointe") + 20                     # south valley is higher than the Bay
    assert s.elev.stats()["max_m"] > 1000                               # Mount Hamilton range


def test_timetables():
    db = gtfs.open_db(MAPS_DIR / "san_jose.gtfs.sqlite")
    rail = load_map("san_jose").view(TRAVEL_MODES["transit"]["stations"])
    lr = gtfs.departures(db, sid(rail, "Convention Center"), WEEKDAY, 8 * 60, limit=40)
    lr = [d for d in lr if d["mode"] == "light_rail"]              # buses stop there too
    assert len([d for d in lr if d["minute"] < 9 * 60]) >= 6 and {d["line"] for d in lr} >= {"Blue Line", "Green Line"}
    # Milpitas is one interchange: BART, the Orange Line and buses
    mil = gtfs.departures(db, sid(rail, "Milpitas", "bart"), WEEKDAY, 8 * 60, limit=120)
    assert {"subway", "light_rail", "bus"} <= {d["mode"] for d in mil}
    ct = gtfs.departures(db, sid(rail, "San Jose Diridon"), WEEKDAY, 7 * 60, limit=60)
    assert {"train", "light_rail"} <= {d["mode"] for d in ct}


# ---------------------------------------------------------------- carving
@pytest.mark.parametrize("units", ["us", "metric"])
def test_every_question_carves_soundly(units):
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=1)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"map_id": "san_jose", "units": units}}, 0)
    snap = g.snap
    qs = [q for q in g.catalog() if q["category"] != "photo"]
    ids = {q["id"] for q in qs}
    assert {"matching.admin.zip", "matching.admin.elementary_district", "matching.admin.tract", "measuring.sea_level",
            "measuring.river", "measuring.coastline", "measuring.water", "matching.airport"} <= ids
    rng = random.Random(21)
    seekers = [snap.station_pt[s] for s in rng.sample(sorted(snap.stations), 3)]
    hiders = sample_hiders(snap, 45, rng)
    unsound, overlap, checked = partition_check(snap, qs, seekers, hiders, rng)
    assert checked > 4000
    assert not unsound, unsound[:10]
    per_q = len(seekers) * len(hiders)
    for qid, n in Counter(x[0] for x in overlap).items():
        # measuring carves are padded to stay sound; sea level keeps a band along the contour
        # (about a tenth of this sample). Where station zones overlap, a spot can belong to either station.
        zone_based = qid in ("matching.transit_line", "matching.station_name_length")
        assert (qid.startswith(("measuring.", "weather.")) or zone_based) and n <= 0.12 * per_q, (qid, n)


@pytest.mark.parametrize("preset,mode", [("coalition", "transit"), ("three_hunts", "transit"), ("shared_pressure", "car")])
def test_full_games(preset, mode):
    g = new_game("san_jose", preset=preset, travel_mode=mode, seed=8)
    violations, answered = [], []

    def exec_(pid, cmd, now):
        g.handle(pid, cmd, now)
        if cmd["type"] == "answer":
            r = g.round
            a = r.asks[cmd["ask"]]
            answered.append(a["qid"])
            hp = g.hider_point(r)
            base = g.base_region()
            reg = g.snap.carve(base, r.carves[a["carve_key"]], g.zone_radius())
            if base.buffer(1).contains(hp) and not reg.buffer(1).contains(hp):
                violations.append((a["qid"], a["answer"]))

    sim = Sim(g, seed=9, executor=exec_)
    t = 0
    while g.phase == "playing" and t < 3600 * 60:
        t += 30
        g.tick(t)
        sim.step(t)
    assert g.phase == "finished" and len(answered) >= 8 and not violations, violations


def test_advisor_from_diridon():
    g = new_game("san_jose", seed=2, advisor=True)
    seeker = next(p for p in g.players.values() if p.team in g.round.seekers)
    st = g.snap.stations[sid(g.snap, "San Jose Diridon")]
    adv = g.advise(seeker.id, [st["lon"], st["lat"]], limit=8, budget_s=120)
    assert adv["best"] and not adv["partial"]
    assert adv["best"][0]["bits"] >= 0.9                    # something splits the valley roughly in half


# ---------------------------------------------------------------- card maker on real campus outlines
def test_card_maker_with_real_census_campuses():
    gj = json.loads((Path(__file__).parent / "fixtures" / "census_colleges_bay_area.geojson").read_text())
    snap = load_map("san_jose").view(TRAVEL_MODES["transit"]["stations"])
    fetch = lambda spec, bbox: sources.fetch_census(spec, bbox, get=lambda url, params: {"features": [
        f for f in gj["features"] if _bbox_hit(f, params)]})
    layer = pipeline.build_layer(snap, {"type": "category", "preset": "college"}, {"census": fetch}, log=lambda *_: None)
    names = {f["name"] for f in layer["features"]}
    assert {"San Jose State University", "Santa Clara University", "Stanford University"} <= names
    assert layer["coverage"]["complete"] and layer["counts"]["multi_source"] == 0
    assert all(f.get("geom") for f in layer["features"])         # campuses are areas
    raw = dict(snap.raw)
    raw["pois"] = dict(raw["pois"]) | {"cat_college": layer["features"]}
    s = Snapshot(raw)
    sjsu = next(i for i, f in enumerate(layer["features"]) if f["name"] == "San Jose State University")
    inside = s.poi_geom["cat_college"][sjsu].representative_point()
    assert s.nearest("cat_college", inside) == (sjsu, 0.0)           # standing on campus: that campus
    rng = random.Random(4)
    qs = [{"id": c, "category": c, "kind": "poi", "layer": "cat_college", **({"reach": 8000} if c == "tentacles" else {})}
          for c in ("matching", "measuring", "tentacles")]
    seekers = [s.station_pt[k] for k in rng.sample(sorted(s.stations), 4)]
    unsound, _, checked = partition_check(s, qs, seekers, sample_hiders(s, 50, rng), rng)
    assert checked == 600 and not unsound


def _bbox_hit(f, params):
    w, s_, e, n = map(float, params["geometry"].split(","))
    from shapely.geometry import box
    return shape(f["geometry"]).intersects(box(w, s_, e, n))


# ---------------------------------------------------------------- after `python -m tools.add_osm_places san_jose`
def test_osm_places_if_added():
    s = load_map("san_jose")
    if "park" not in s.pois:
        pytest.skip("OSM places not added yet (python -m tools.add_osm_places san_jose)")
    names = lambda layer: " | ".join(p["name"] for p in s.pois.get(layer, [])).lower()
    assert "king" in names("library") and len(s.pois["library"]) >= 15
    assert "happy hollow" in names("zoo") + names("park") + names("amusement_park")
    assert "winchester mystery house" in names("landmark") + names("museum")
    assert "the tech" in names("museum")
    assert sum(1 for p in s.pois["park"] if p.get("geom")) > 0.8 * len(s.pois["park"])
    cov = s.raw["meta"]["osm_places"]["coverage"]
    assert all(cov[k]["complete"] for k in ("park", "library", "hospital", "museum", "movie_theater"))
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=1)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"map_id": "san_jose"}}, 0)
    cat = g.catalog()
    assert {"matching.park", "matching.hospital", "measuring.museum"} <= {q["id"] for q in cat}
    # a card-maker library layer may stand in for the built-in one, but there is never a duplicate
    assert sum(q["category"] == "measuring" and q["label"].lower() == "library" for q in cat) == 1
