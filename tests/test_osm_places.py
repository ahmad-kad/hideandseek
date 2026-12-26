"""OSM places step, offline: a fake Overpass answers per query with made-up places on the demo city."""
import random
import re

from shapely.geometry import Point

from hideseek.geo import Snapshot, load_map
from hideseek.osm_places import add_places
from tests.test_real_map import partition_check, sample_hiders


def fake_overpass(snap, seed=1):
    rng = random.Random(seed)
    x0, y0, x1, y1 = snap.boundary.bounds
    calls = []

    def ll(x, y):
        lon, lat = snap.ll(Point(x, y))
        return {"lon": lon, "lat": lat}

    def fetch(q):
        calls.append(q)
        els = []
        if '"leisure"="park"' in q:          # parks as outlines (ways), some outside the map
            for i in range(25):
                cx, cy = rng.uniform(x0 - 4000, x1 + 4000), rng.uniform(y0 - 4000, y1 + 4000)
                w = rng.uniform(80, 500)
                ring = [ll(cx - w, cy - w), ll(cx + w, cy - w), ll(cx + w, cy + w), ll(cx - w, cy + w), ll(cx - w, cy - w)]
                els.append({"type": "way", "id": 100 + i, "tags": {"name": f"Park {i}", "leisure": "park"}, "geometry": ring})
        elif '"amenity"="library"' in q:
            for i in range(12):
                p = ll(rng.uniform(x0, x1), rng.uniform(y0, y1))
                els.append({"type": "node", "id": 200 + i, **p, "tags": {"name": f"Library {i}", "addr:street": "Main St"}})
        elif '"natural"="peak"' in q:
            for i in range(4):
                p = ll(rng.uniform(x0, x1), rng.uniform(y0, y1))
                els.append({"type": "node", "id": 300 + i, **p, "tags": {"name": f"Peak {i}", "ele": f"{200 + i * 50}"}})
        elif "place" in q and "neighbourhood" in q:   # two neighbourhoods covering the west half
            mx = (x0 + x1) / 2
            for i, (a, b) in enumerate([(y0, (y0 + y1) / 2), ((y0 + y1) / 2, y1)]):
                ring = [ll(x0 - 100, a), ll(mx, a), ll(mx, b), ll(x0 - 100, b), ll(x0 - 100, a)]
                els.append({"type": "way", "id": 400 + i, "tags": {"name": f"Hood {i}", "place": "neighbourhood"}, "geometry": ring})
        return {"elements": els}
    return fetch, calls


def test_places_added_with_outlines_neighbourhoods_and_coverage():
    raw = load_map("testville").raw
    fetch, calls = fake_overpass(load_map("testville"))
    logs = []
    out = add_places(raw, fetch, log=logs.append)
    assert len(out["pois"]["park"]) == 25 and all(p.get("geom") for p in out["pois"]["park"])
    assert len(out["pois"]["library"]) == 12 and out["pois"]["library"][0]["addr"] == "Main St"
    assert {p["ele_m"] for p in out["pois"]["mountain"]} == {200.0, 250.0, 300.0, 350.0}
    assert [r["name"] for r in out["admin"]["neighbourhood"]] and len(out["admin"]["neighbourhood"]) == 2
    cov = out["meta"]["osm_places"]["coverage"]
    assert cov["library"]["complete"] and cov["park"]["areas"] == 25
    # fetched beyond the map: rare kinds much further than common ones
    nums = lambda q: [float(x) for x in re.findall(r"\((-?[\d.]+),(-?[\d.]+),(-?[\d.]+),(-?[\d.]+)\)", q)[0]]
    zoo_q = next(q for q in calls if '"tourism"="zoo"' in q)
    lib_q = next(q for q in calls if '"amenity"="library"' in q)
    assert nums(zoo_q)[2] - nums(zoo_q)[0] > 4 * (nums(lib_q)[2] - nums(lib_q)[0]) / 2
    assert "airport" not in [k for k in out["pois"] if k not in raw.get("pois", {})]   # kept from OurAirports


def test_osm_places_carve_soundly():
    raw = load_map("testville").raw
    fetch, _ = fake_overpass(load_map("testville"), seed=3)
    s = Snapshot(add_places(raw, fetch, log=lambda *_: None))
    qs = [{"id": f"{c}.park", "category": c, "kind": "poi", "layer": "park", **({"reach": 2000} if c == "tentacles" else {})}
          for c in ("matching", "measuring", "tentacles")]
    qs.append({"id": "matching.admin.neighbourhood", "category": "matching", "kind": "admin", "layer": "neighbourhood"})
    rng = random.Random(5)
    seekers = [s.station_pt[k] for k in rng.sample(sorted(s.stations), 5)]
    unsound, _, checked = partition_check(s, qs, seekers, sample_hiders(s, 50, rng), rng)
    assert checked == 1000 and not unsound
