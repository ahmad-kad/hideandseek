"""Infrastructure questions: utility places and line targets (freeways, power lines)."""
import copy

import numpy as np
import pytest
import shapely
from shapely.geometry import LineString, Point, mapping

from hideseek.data.questions import INFRA_LAYERS, INFRA_LINES, _a, build_catalog
from hideseek.geo import Snapshot, read_map
from hideseek.osm_places import _fallback_name, add_infra_lines, fetch_lines


def _snap_with_freeway():
    """testville with one straight freeway through the middle and two fire stations."""
    raw = copy.deepcopy(read_map("testville"))
    snap = Snapshot(raw)
    c = snap.boundary.centroid
    x0, _, x1, _ = snap.boundary.bounds
    road = LineString([(x0 - 5000, c.y), (x1 + 5000, c.y)])
    raw["infra_lines"] = {"freeway": [mapping(snap.proj.to_ll(road))]}
    raw["pois"] = dict(raw.get("pois") or {}, fire_station=[
        {"id": "n1", "name": "Fire station 1", "lon": snap.ll(c)[0], "lat": snap.ll(c)[1]},
        {"id": "n2", "name": "Fire station 2", "lon": snap.ll(Point(c.x + 3000, c.y))[0], "lat": snap.ll(Point(c.x + 3000, c.y))[1]},
    ])
    return Snapshot(raw), road, c


def test_line_target_distance_and_answer():
    snap, road, c = _snap_with_freeway()
    near, far = Point(c.x, c.y + 300), Point(c.x, c.y + 2000)
    road_m = snap.proj.to_m(snap.proj.to_ll(road))        # same rounding as the stored line
    assert snap.measure_distance("infra_line", "freeway", near) == pytest.approx(road_m.distance(near), abs=1)
    q = {"id": "measuring.line.freeway", "category": "measuring", "kind": "infra_line", "layer": "freeway"}
    assert snap.answer(q, near, far, {})["value"] == "closer"
    assert snap.answer(q, far, near, {})["value"] == "further"


def test_line_target_within_many_matches_exact_distances():
    snap, _, c = _snap_with_freeway()
    ys = c.y + np.array([10.0, 490.0, 510.0, 3000.0])
    xs = np.full(len(ys), c.x)
    pts = shapely.points(np.column_stack([xs, ys]))
    got = snap.within_many("infra_line", "freeway", xs, ys, pts, 500.0)
    want = [snap.measure_distance("infra_line", "freeway", Point(x, y)) <= 500.0 for x, y in zip(xs, ys)]
    assert list(got) == want


def test_closer_constraint_is_a_band_around_the_line():
    snap, _, c = _snap_with_freeway()
    q = {"id": "measuring.line.freeway", "category": "measuring", "kind": "infra_line", "layer": "freeway"}
    seeker = Point(c.x, c.y + 1000)
    g, mode = snap.constraint(q, "closer", seeker, {}, 400.0)
    assert mode == "in"
    assert g.covers(Point(c.x + 2000, c.y + 900)) and not g.covers(Point(c.x, c.y + 1500))


def test_catalog_offers_infra_only_when_enabled():
    snap, _, _ = _snap_with_freeway()
    layers = snap.layers_summary()
    assert layers["infra_lines"] == {"freeway": 1}
    off = {q["id"] for q in build_catalog("small", "us", layers)}
    on = {q["id"]: q for q in build_catalog("small", "us", layers, infra=True)}
    assert not any(i.startswith(("measuring.line.", "matching.fire_station")) for i in off)
    assert {"measuring.line.freeway", "matching.fire_station", "measuring.fire_station"} <= set(on)
    assert "measuring.line.power_line" not in on            # no power lines on this map
    assert on["measuring.line.freeway"]["prompt"].endswith("further from a freeway?")
    assert set(INFRA_LINES) == {"freeway", "power_line"} and "substation" in INFRA_LAYERS


def test_articles_in_prompts():
    assert _a("aquarium") == "an aquarium" and _a("electrical substation") == "an electrical substation"
    assert _a("park") == "a park"


def test_unnamed_places_get_readable_names():
    assert _fallback_name("Fire station", {"ref": "12"}) == "Fire station 12"
    assert _fallback_name("Landfill", {"addr:street": "Dixon Landing Rd"}) == "Landfill (Dixon Landing Rd)"
    assert _fallback_name("Post office", {"operator": "USPS"}) == "Post office (USPS)"
    assert _fallback_name("Power plant", {}) == "Power plant"


def _way(i, pts):
    return {"type": "way", "id": i, "geometry": [{"lon": x, "lat": y} for x, y in pts]}


def test_fetch_lines_merges_touching_ways_and_drops_duplicates():
    data = {"elements": [_way(1, [(0, 0), (0.01, 0)]), _way(2, [(0.01, 0), (0.02, 0)]), _way(2, [(0.01, 0), (0.02, 0)]),
                         _way(3, [(1, 1), (1.01, 1.01)]), {"type": "node", "id": 9, "lat": 0, "lon": 0}]}
    out = fetch_lines('way["highway"="motorway"]', [0, 0, 1, 1], lambda q: data)
    assert sorted(len(g["coordinates"]) for g in out) == [2, 2]     # 1+2 merged (and simplified to a straight line)


def test_add_infra_lines_keeps_the_rest_of_the_map():
    raw = read_map("testville")
    calls = []

    def fetch(q):
        calls.append(q)
        return {"elements": [_way(1, [(-0.01, 0), (0.01, 0)])]} if "motorway" in q else {"elements": []}

    out = add_infra_lines(raw, fetch, log=lambda m: None)
    assert len(out["infra_lines"]["freeway"]) == 1 and out["infra_lines"]["power_line"] == []
    assert out["stations"] is raw["stations"] and "infra_lines" not in raw
    motorway = [q for q in calls if "motorway" in q]
    assert motorway and len(motorway) * 2 == len(calls)    # same tiles for each line kind


def test_line_grid_covers_box_in_small_tiles():
    from hideseek.osm_places import _grid
    tiles = _grid([37.0, -122.3, 37.6, -121.6], 0.25)
    assert len(tiles) == 3 * 3
    assert all(t[2] - t[0] <= 0.25 + 1e-9 and t[3] - t[1] <= 0.25 + 1e-9 for t in tiles)
    assert min(t[0] for t in tiles) == 37.0 and max(t[3] for t in tiles) == -121.6
