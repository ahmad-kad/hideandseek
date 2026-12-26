"""Offline test of the OSM builder against a tiny synthetic Overpass response."""
from hideseek.osm_build import build


def fake_fetch(q: str) -> dict:
    if "public_transport" in q:
        return {"elements": [
            {"type": "node", "id": 1, "lon": -121.90, "lat": 37.33, "tags": {"railway": "station", "station": "light_rail", "name": "Alpha"}},
            {"type": "node", "id": 2, "lon": -121.88, "lat": 37.34, "tags": {"public_transport": "station", "light_rail": "yes", "name": "Beta Station"}},
            {"type": "node", "id": 3, "lon": -121.86, "lat": 37.35, "tags": {"railway": "station", "name": "Gamma"}},
            {"type": "node", "id": 4, "lon": -121.8601, "lat": 37.3501, "tags": {"railway": "station", "name": "Gamma Caltrain"}},
            {"type": "node", "id": 5, "lon": -121.87, "lat": 37.30, "tags": {"public_transport": "station", "bus": "yes", "name": "Bus depot"}},
        ]}
    if 'rel["route"' in q:
        return {"elements": [
            {"type": "relation", "id": 10, "tags": {"route": "light_rail", "network": "VTA", "colour": "blue", "ref": "901", "name": "Blue: A => B"},
             "members": [{"type": "way", "ref": 100, "role": ""}, {"type": "node", "ref": 1001, "role": "stop"}, {"type": "node", "ref": 1002, "role": "stop"}]},
            {"type": "relation", "id": 11, "tags": {"route": "train", "network": "Caltrain", "ref": "Local"},
             "members": [{"type": "way", "ref": 101, "role": ""}]},
            {"type": "way", "id": 100, "nodes": [1001, 1003, 1002]},
            {"type": "way", "id": 101, "nodes": [1002, 1004]},
            {"type": "node", "id": 1001, "lon": -121.9, "lat": 37.33},
            {"type": "node", "id": 1002, "lon": -121.88, "lat": 37.34},
            {"type": "node", "id": 1003, "lon": -121.89, "lat": 37.335},
            {"type": "node", "id": 1004, "lon": -121.86, "lat": 37.35},
        ]}
    if '"museum"' in q:
        return {"elements": [{"type": "node", "id": 7, "lon": -121.89, "lat": 37.33, "tags": {"name": "Tech Museum"}},
                             {"type": "way", "id": 8, "center": {"lon": -121.87, "lat": 37.34}, "tags": {"name": "History Park"}}]}
    if '"place"~' in q:
        return {"elements": []}
    if "administrative" in q:
        def rel(i, name, x0, x1):
            ring = [(x0, 37.30), (x1, 37.30), (x1, 37.40), (x0, 37.40), (x0, 37.30)]
            return {"type": "relation", "id": i, "tags": {"name": name},
                    "members": [{"type": "way", "role": "outer", "geometry": [{"lon": x, "lat": y} for x, y in ring]}]}
        return {"elements": [rel(20, "San Jose", -121.95, -121.87), rel(21, "Santa Clara", -121.87, -121.80)]}
    return {"elements": []}


def fake_tiger(layer, bbox):
    def f(name, x0, x1):
        return {"type": "Feature", "properties": {"NAME": name},
                "geometry": {"type": "Polygon", "coordinates": [[[x0, 37.28], [x1, 37.28], [x1, 37.42], [x0, 37.42], [x0, 37.28]]]}}
    return {"type": "FeatureCollection", "features": [f(f"District {layer}A", -121.96, -121.88), f(f"District {layer}B", -121.88, -121.79)]}


def test_build_from_synthetic_overpass():
    spec = {"id": "t", "name": "T", "bbox": [37.28, -121.96, 37.42, -121.79], "modes": ["light_rail", "train"],
            "networks": ["VTA", "Caltrain"], "osm_admin": {"city": "8"}, "tiger": {"congressional": 0}}
    snap = build(spec, fetch=fake_fetch, tiger=fake_tiger, log=lambda *_: None, write=False)
    names = sorted(s["name"] for s in snap["stations"])
    assert names == ["Alpha", "Beta", "Gamma"]           # bus station dropped, Gamma platforms merged
    assert snap["line_geometry"]
    assert len(snap["pois"]["museum"]) == 2
    assert [r["name"] for r in snap["admin"]["city"]] == ["San Jose", "Santa Clara"]
    assert snap["admin_meta"]["congressional"]["count"] == 2
    from hideseek.geo import Snapshot
    s = Snapshot(snap)
    assert s.layers_summary()["stations"] == 3


def test_build_with_gtfs_feeds():
    from tests.test_gtfs import CT, LR
    spec = {"id": "t2", "name": "T2", "bbox": [37.2, -122.1, 37.5, -121.8], "feeds": {"vta": "x", "caltrain": "y"},
            "modes": ["light_rail", "train"], "osm_admin": {"city": "8"}, "tiger": {"state_senate": 1}}
    blobs = {"x": LR, "y": CT}
    snap = build(spec, fetch=fake_fetch, tiger=fake_tiger, get=lambda u: blobs[u], log=lambda *_: None, write=False)
    assert sorted(s["name"] for s in snap["stations"]) == ["Alpha", "Diridon", "Lawrence"]
    assert set(snap["admin"]) == {"city", "state_senate"}


def test_build_bakes_elevation_and_survives_terrain_failure():
    import io
    from PIL import Image

    def flat_tile(z, x, y):  # Terrarium encoding of 120 m everywhere
        v = 120 + 32768
        img = Image.new("RGB", (256, 256), (v // 256, v % 256, 0))
        buf = io.BytesIO(); img.save(buf, "PNG"); return buf.getvalue()

    spec = {"id": "t3", "name": "T3", "bbox": [37.28, -121.96, 37.42, -121.79], "modes": ["light_rail", "train"],
            "networks": ["VTA", "Caltrain"], "osm_admin": {"city": "8"}, "elevation": True}
    logs = []
    build(spec, fetch=fake_fetch, tiger=fake_tiger, log=logs.append, write=False, terrain=flat_tile)
    assert any("Elevation grid" in m and "120 to 120 m" in m for m in logs), logs[-3:]

    def broken(z, x, y):
        raise OSError("host blocked")
    logs.clear()
    snap = build(spec, fetch=fake_fetch, tiger=fake_tiger, log=logs.append, write=False, terrain=broken)
    assert snap["stations"] and any("elevation skipped" in m for m in logs)


def test_mirrors_stick_to_the_one_that_answers_and_cool_down_failures():
    from hideseek.osm_build import _Mirrors

    m = _Mirrors(["a", "b", "c"])
    assert m.pick() == "a"
    m.bad("a")
    assert m.pick() == "b" and m.wait_s("a") > 0
    m.ok("c")
    assert m.pick() == "c" and m.urls[0] == "c"
    m.bad("c", retry_after=120)
    assert m.wait_s("c") >= 119 and m.pick() == "b"


def test_too_heavy_queries_are_split_into_tiles_and_merged_once():
    from hideseek.osm_build import OverpassTooBig, fetch_tiled

    calls = []

    def fetch(q):
        s, w, n, e = map(float, q.split("|"))
        calls.append((s, w, n, e))
        if n - s > 0.5:
            raise OverpassTooBig("Query timed out")
        # one element in every tile, plus one big element that touches all of them
        return {"elements": [{"type": "node", "id": hash((s, w))}, {"type": "way", "id": 1}]}

    out = fetch_tiled(lambda b: "|".join(map(str, b)), [0.0, 0.0, 1.0, 1.0], fetch)
    ids = [(el["type"], el["id"]) for el in out["elements"]]
    assert len(calls) == 5                                   # the whole box, then its 4 quarters
    assert len(ids) == len(set(ids)) == 5 and ("way", 1) in ids
