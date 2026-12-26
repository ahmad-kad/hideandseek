"""Card maker: brand catalog, source adapters, conflation, coverage, area places, ratings, games."""
import json
import random
import shutil
import zipfile

import pytest
from shapely.geometry import Point, box, mapping

from hideseek import geo
from hideseek.engine import Game
from hideseek.poi import catalog, pipeline, sources, store
from hideseek.sim import Sim

ZONE = 402.336


@pytest.fixture()
def maps(tmp_path, monkeypatch):
    """A private copy of the maps folder, so layer files never touch the real one."""
    for f in geo.MAPS_DIR.glob("testville*"):
        shutil.copy(f, tmp_path / f.name)
    monkeypatch.setattr(geo, "MAPS_DIR", tmp_path)
    geo._CACHE.clear()
    geo._ELEV.clear()
    yield tmp_path
    geo._CACHE.clear()
    geo._ELEV.clear()


def town_points(snap, n, seed, spread=1.0):
    """n random lon/lat spots over the map's box, scaled by `spread` around its centre."""
    rng = random.Random(seed)
    x0, y0, x1, y1 = snap.boundary.bounds
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    out = []
    for _ in range(n):
        x = cx + (rng.random() - 0.5) * (x1 - x0) * spread
        y = cy + (rng.random() - 0.5) * (y1 - y0) * spread
        out.append(snap.ll(Point(x, y)))
    return out


def world_fetch(points, name="Burger Barn", tag="atp"):
    """A fake source holding a fixed world of places; returns those inside the asked bbox."""
    def fetch(spec, bbox):
        s, w, n, e = bbox
        return [{"name": f"{name} #{i}", "lon": lon, "lat": lat, "src": f"{tag}:{i}"}
                for i, (lon, lat) in enumerate(points) if s <= lat <= n and w <= lon <= e]
    return fetch


# ---------------------------------------------------------------- catalog
def test_brand_catalog_finds_us_chains():
    hits = catalog.search_brands("in-n-out")
    assert hits[0]["name"] == "In-N-Out Burger" and hits[0]["wikidata"] == "Q1205312"
    assert catalog.search_brands("mcdonald")[0]["wikidata"] == "Q38076"
    assert catalog.brand_by_qid("Q37158")["name"] == "Starbucks"
    assert len(catalog.brands()["brands"]) > 3000
    assert {"McDonald's", "In-N-Out Burger", "Starbucks"} <= {b["name"] for b in catalog.popular()}


def test_layer_keys_and_wording():
    spec = {"type": "brand", "wikidata": "Q1205312", "name": "In-N-Out Burger"}
    assert catalog.layer_key(spec) == "brand_q1205312"
    assert catalog.describe({"type": "category", "preset": "park"})["area"] is True
    assert catalog.describe({"type": "category", "preset": "library"})["plural"] == "libraries"
    assert catalog.describe({"type": "category", "preset": "park"})["plural"] == "parks"


# ---------------------------------------------------------------- adapters
def test_overpass_query_and_parse():
    spec = {"type": "brand", "wikidata": "Q1205312", "name": "In-N-Out Burger", "tags": {"amenity": "fast_food"}}
    q = sources.osm_query(spec, [37.0, -122.5, 37.8, -121.5])
    assert '["brand:wikidata"="Q1205312"]' in q and "(37.0,-122.5,37.8,-121.5)" in q and "out center" in q
    data = {"elements": [
        {"type": "node", "id": 1, "lat": 37.4, "lon": -122.1, "tags": {"name": "In-N-Out Burger", "addr:street": "El Camino Real"}},
        {"type": "way", "id": 2, "center": {"lat": 37.3, "lon": -121.9}, "tags": {"brand": "In-N-Out Burger"}},
    ]}
    feats = sources.from_overpass(data, area=False)
    assert [f["src"] for f in feats] == ["osm:n1", "osm:w2"] and feats[0]["addr"] == "El Camino Real"
    park = {"elements": [{"type": "way", "id": 9, "tags": {"name": "Oak Park"}, "geometry": [
        {"lat": 37.0, "lon": -122.0}, {"lat": 37.0, "lon": -121.99}, {"lat": 37.01, "lon": -121.99},
        {"lat": 37.01, "lon": -122.0}, {"lat": 37.0, "lon": -122.0}]}]}
    f = sources.from_overpass(park, area=True)[0]
    assert f["geom"]["type"] == "Polygon" and -122.0 < f["lon"] < -121.99


def _atp_zip(path, feats_by_spider):
    with zipfile.ZipFile(path, "w") as z:
        for spider, feats in feats_by_spider.items():
            z.writestr(f"output/{spider}.geojson", json.dumps({"type": "FeatureCollection", "features": feats}))


def test_all_the_places_zip(tmp_path):
    def ft(qid, lon, lat, ref):
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {"brand:wikidata": qid, "name": "In-N-Out Burger", "ref": ref, "@spider": "in_n_out",
                               "addr:full": f"{ref} Main St"}}
    p = tmp_path / "output.zip"
    _atp_zip(p, {"in_n_out": [ft("Q1205312", -122.1, 37.4, "1"), ft("Q1205312", -118.2, 34.0, "2")],
                 "mcdonalds": [ft("Q38076", -122.1, 37.41, "9")]})
    with zipfile.ZipFile(p) as z:
        idx = sources.atp_index(z)
    assert idx["Q1205312"] == ["output/in_n_out.geojson"]
    feats = sources.fetch_atp({"type": "brand", "wikidata": "Q1205312"}, [37.0, -122.5, 37.8, -121.5], p, idx)
    assert len(feats) == 1 and feats[0]["src"] == "atp:in_n_out:1" and feats[0]["addr"] == "1 Main St"


def test_overture_parquet(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    path = tmp_path / "places.parquet"
    con = duckdb.connect()
    con.execute(f"""COPY (SELECT * FROM (VALUES
        ('a1', {{'primary': 'In-N-Out Burger'}}, {{'wikidata': 'Q1205312', 'names': {{'primary': 'In-N-Out Burger'}}}},
         'fast_food_restaurant', 0.95, [{{'freeform': '1 Main St'}}], {{'xmin': -122.1, 'ymin': 37.4, 'xmax': -122.1, 'ymax': 37.4}}),
        ('a2', {{'primary': 'In-N-Out Burger'}}, {{'wikidata': 'Q1205312', 'names': {{'primary': 'In-N-Out Burger'}}}},
         'fast_food_restaurant', 0.30, [{{'freeform': '2 Main St'}}], {{'xmin': -122.0, 'ymin': 37.3, 'xmax': -122.0, 'ymax': 37.3}}),
        ('b1', {{'primary': 'Big Mac Place'}}, {{'wikidata': 'Q38076', 'names': {{'primary': 'McDonald''s'}}}},
         'fast_food_restaurant', 0.9, [{{'freeform': '3 Main St'}}], {{'xmin': -122.1, 'ymin': 37.4, 'xmax': -122.1, 'ymax': 37.4}})
      ) t(id, names, brand, basic_category, confidence, addresses, bbox)) TO '{path}' (FORMAT PARQUET)""")
    feats = sources.fetch_overture({"type": "brand", "wikidata": "Q1205312"}, [37.0, -122.5, 37.8, -121.5], str(path))
    assert [f["src"] for f in feats] == ["overture:a1"]            # low-confidence record dropped
    assert feats[0]["addr"] == "1 Main St" and feats[0]["lon"] == pytest.approx(-122.1)


def test_imls_and_files():
    csv_text = ("FSCSKEY,FSCS_SEQ,LIBNAME,ADDRESS,CITY,STABR,C_OUT_TY,LATITUDE,LONGITUD\n"
                "CA0001,001,PALO ALTO CITY LIBRARY,270 FOREST AVE,PALO ALTO,CA,CE,37.44,-122.16\n"
                "CA0001,002,BOOKMOBILE,,PALO ALTO,CA,BS,37.45,-122.16\n"
                "CA0002,001,FAR AWAY LIBRARY,,FRESNO,CA,CE,36.7,-119.8\n")
    feats = sources.fetch_imls([37.0, -122.5, 37.8, -121.5], csv_text)
    assert [f["name"] for f in feats] == ["Palo Alto City Library"] and feats[0]["src"] == "imls:CA0001-001"
    gj = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"Name": "Council office"}, "geometry": {"type": "Point", "coordinates": [-122.1, 37.4]}},
        {"type": "Feature", "properties": {"Name": "Big field"}, "geometry": mapping(box(-122.2, 37.2, -122.19, 37.21))}]}
    feats = sources.fetch_file([37.0, -122.5, 37.8, -121.5], json.dumps(gj), "x.geojson")
    assert feats[0]["name"] == "Council office" and "geom" in feats[1]
    feats = sources.fetch_file([37.0, -122.5, 37.8, -121.5], "title,Latitude,Lng\nA,37.4,-122.1\nB,40,-100\n", "x.csv")
    assert [f["name"] for f in feats] == ["A"]
    with pytest.raises(ValueError):
        sources.fetch_file([0, 0, 1, 1], "a,b\n1,2\n", "x.csv")


# ---------------------------------------------------------------- pipeline
def test_conflation_merges_sources(maps):
    snap = geo.load_map("testville")
    pts = town_points(snap, 12, 1)
    osm = [{"name": f"OSM {i}", "lon": lon, "lat": lat, "src": f"osm:n{i}"} for i, (lon, lat) in enumerate(pts[:8])]
    # ATP sees the same 8 stores shifted ~30 m, plus 4 OSM doesn't have
    atp = [{"name": f"ATP {i}", "lon": lon + 0.0003, "lat": lat, "src": f"atp:x:{i}", "addr": f"{i} High St"}
           for i, (lon, lat) in enumerate(pts)]
    out = pipeline.conflate(snap, [("atp", atp), ("osm", osm)])
    assert len(out) == 12
    both = [f for f in out if len(f["srcs"]) == 2]
    assert len(both) == 8 and all(f["name"].startswith("ATP") for f in out)   # first source wins names


def test_coverage_widens_search(maps):
    snap = geo.load_map("testville")
    # only 3 stores, all ~20 km east of the map: the first 15 km search finds none of them near enough
    x0, y0, x1, y1 = snap.boundary.bounds
    far = [snap.ll(Point(x1 + 20_000 + i * 3000, (y0 + y1) / 2 + i * 2000)) for i in range(3)]
    # one store just inside the 15 km search box: found first, but the far ones may be nearer for the east side
    edge = [snap.ll(Point(x0 - 14_000, (y0 + y1) / 2))]
    logs = []
    layer = pipeline.build_layer(snap, {"type": "brand", "wikidata": "Q9", "name": "Burger Barn"},
                                 {"atp": world_fetch(far + edge)}, log=logs.append)
    assert layer["coverage"]["complete"] and layer["coverage"]["margin_m"] > 15_000
    assert any("widening" in m for m in logs)
    assert layer["counts"]["total"] == 4


def test_no_places_is_an_error(maps):
    snap = geo.load_map("testville")
    with pytest.raises(pipeline.IngestError):
        pipeline.build_layer(snap, {"type": "brand", "wikidata": "Q9", "name": "Nowhere"}, {"atp": world_fetch([])},
                             log=lambda *_: None)


def test_ratings_flag_useless_layers(maps):
    snap = geo.load_map("testville")
    one = pipeline.build_layer(snap, {"type": "brand", "wikidata": "Q1", "name": "Lonely Diner"},
                               {"atp": world_fetch(town_points(snap, 1, 3, 0.2))}, log=lambda *_: None)
    assert one["quality"]["matching"]["verdict"] == "useless" and one["questions"]["matching"] is False
    assert one["quality"]["measuring"]["verdict"] in ("great", "ok")     # distance still splits the map
    assert any("Only 1" in n for n in one["quality"]["notes"])
    many = pipeline.build_layer(snap, {"type": "brand", "wikidata": "Q2", "name": "Burger Barn"},
                                {"atp": world_fetch(town_points(snap, 60, 4, 1.4))}, log=lambda *_: None)
    # dense chains make a small 'same nearest' cell: usually 'no', so worth a fraction of a bit
    assert many["quality"]["matching"]["verdict"] in ("great", "ok")
    assert many["quality"]["matching"]["bits"] > one["quality"]["matching"]["bits"] + 0.2
    assert many["quality"]["tentacles"]["two_plus_share"] > 0.3


# ---------------------------------------------------------------- area places: canonical nearest
def _parks_layer(snap, seed=7, n_areas=8, n_points=10):
    rng = random.Random(seed)
    x0, y0, x1, y1 = snap.boundary.bounds
    feats = []
    for i in range(n_areas):
        cx, cy = rng.uniform(x0, x1), rng.uniform(y0, y1)
        w, h = rng.uniform(150, 900), rng.uniform(150, 900)
        poly = snap.proj.to_ll(box(cx - w, cy - h, cx + w, cy + h).buffer(60))
        rp = poly.representative_point()
        feats.append({"name": f"Park {i}", "lon": rp.x, "lat": rp.y, "geom": mapping(poly)})
    for i, (lon, lat) in enumerate(town_points(snap, n_points, seed + 1)):
        feats.append({"name": f"Pocket park {i}", "lon": lon, "lat": lat})
    return feats


def test_area_cells_partition_and_answers_agree(maps):
    snap = geo.load_map("testville")
    raw = dict(snap.raw)
    raw["pois"] = dict(raw["pois"]) | {"parks": _parks_layer(snap)}
    s = geo.Snapshot(raw)
    cells = s.cells("parks")
    assert len(cells) == len(raw["pois"]["parks"])
    region = s.candidate_region(ZONE)
    total = sum(region.intersection(c).area for c in cells.values())
    assert total == pytest.approx(region.area, rel=1e-6)            # disjoint and complete
    rng = random.Random(3)
    x0, y0, x1, y1 = s.boundary.bounds
    for _ in range(400):
        p = Point(rng.uniform(x0, x1), rng.uniform(y0, y1))
        i, d = s.nearest("parks", p)
        assert cells[i].buffer(0.5).covers(p)
        g = s.poi_geom["parks"][i]
        if g.covers(p):
            assert d == 0
        else:   # canonical distance is within half a sample spacing of the true edge distance
            true_best = min(gg.distance(p) for gg in s.poi_geom["parks"])
            assert d - true_best <= s.SAMPLE_M / 2 + 0.01


def test_area_questions_sound(maps):
    """Matching, measuring and tentacles on area places: the true answer's carve keeps the hider."""
    snap = geo.load_map("testville")
    raw = dict(snap.raw)
    raw["pois"] = dict(raw["pois"]) | {"parks": _parks_layer(snap, seed=11)}
    s = geo.Snapshot(raw)
    rng = random.Random(5)
    seekers = [s.station_pt[k] for k in rng.sample(sorted(s.stations), 6)]
    sids = sorted(s.stations)
    qs = [{"id": "m", "category": "matching", "kind": "poi", "layer": "parks"},
          {"id": "d", "category": "measuring", "kind": "poi", "layer": "parks"},
          {"id": "t", "category": "tentacles", "kind": "poi", "layer": "parks", "reach": 3000}]
    bad = 0
    for q in qs:
        for sk in seekers:
            for _ in range(60):
                c = s.station_pt[rng.choice(sids)]
                hp = Point(c.x + rng.uniform(-350, 350), c.y + rng.uniform(-350, 350))
                ans = s.answer(q, hp, sk, {})["value"]
                res = s.constraint(q, ans, sk, {}, ZONE)
                if res is None:
                    continue
                g, mode = res
                ok = g.buffer(1).covers(hp) if mode == "in" else not g.buffer(-1).contains(hp)
                bad += not ok
    assert bad == 0


def test_measuring_when_seekers_stand_in_the_park(maps):
    snap = geo.load_map("testville")
    raw = dict(snap.raw)
    feats = _parks_layer(snap, seed=2, n_areas=3, n_points=0)
    raw["pois"] = dict(raw["pois"]) | {"parks": feats}
    s = geo.Snapshot(raw)
    park = s.poi_geom["parks"][0]
    inside = park.representative_point()
    q = {"id": "d", "category": "measuring", "kind": "poi", "layer": "parks"}
    other = s.poi_geom["parks"][1].representative_point()
    assert s.answer(q, other, inside, {})["value"] == "further"       # can't be closer than 0
    assert s.constraint(q, "further", inside, {}, ZONE) is None      # rules nothing out


# ---------------------------------------------------------------- end to end: layer -> questions -> game
def test_layer_becomes_questions_and_game_is_pinned(maps):
    snap = geo.load_map("testville")
    layer = pipeline.build_layer(snap, {"type": "brand", "wikidata": "Q2", "name": "Burger Barn"},
                                 {"atp": world_fetch(town_points(snap, 40, 8, 1.3))}, log=lambda *_: None)
    layer["questions"]["tentacles"] = {"enabled": True, "reach_m": 1609.344}
    store.save_layer("testville", layer)
    assert (maps / "testville.layers.json").exists()

    g = Game("abcdef12", "t", "Host", sandbox=True, seed=4)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"map_id": "testville", "units": "us"}}, 0)
    ids = {q["id"] for q in g.catalog()}
    assert {"matching.brand_q2", "measuring.brand_q2", "tentacles.brand_q2"} <= ids
    q = g.q_by_id("measuring.brand_q2")
    assert q["prompt"] == "Compared to me, are you closer to or further from a Burger Barn?"
    assert g.q_by_id("tentacles.brand_q2")["prompt"].startswith("Of all the Burger Barn locations within 1 mi")

    # leave it out of this game
    g.handle(g.host_id, {"type": "update_settings", "settings": {"custom_layers": []}}, 0)
    assert "matching.brand_q2" not in {q["id"] for q in g.catalog()}
    g.handle(g.host_id, {"type": "update_settings", "settings": {"custom_layers": None}}, 0)

    g.handle(g.host_id, {"type": "add_bots", "per_team": 1}, 0)
    g.handle(g.host_id, {"type": "join_team", "team": None}, 0)
    g.handle(g.host_id, {"type": "start"}, 0)
    n_before = len(g.snap.pois["brand_q2"])
    store.delete_layer("testville", "brand_q2")                # mid-game edit must not leak in
    assert "brand_q2" not in geo.load_map("testville").pois
    assert len(g.snap.pois["brand_q2"]) == n_before

    # play it out; bots ask whatever they like, including the new questions
    violations, asked = [], []

    def exec_(pid, cmd, now):
        g.handle(pid, cmd, now)
        if cmd["type"] == "answer":
            r = g.round
            a = r.asks[cmd["ask"]]
            asked.append(a["qid"])
            hp = g.hider_point(r)
            base = g.base_region()
            reg = g.snap.carve(base, r.carves[a["carve_key"]], g.zone_radius())
            if base.buffer(1).contains(hp) and not reg.buffer(1).contains(hp):
                violations.append(a["qid"])
    sim = Sim(g, seed=9, executor=exec_)
    t = 0
    while g.phase == "playing" and t < 3600 * 50:
        t += 30
        g.tick(t)
        sim.step(t)
    assert g.phase == "finished" and not violations


# ---------------------------------------------------------------- server: card maker + advisor
def test_card_maker_api_and_advisor(maps):
    from fastapi.testclient import TestClient
    import hideseek.server as srv

    c = TestClient(srv.app)
    assert c.get("/api/places/brands", params={"q": "in-n-out"}).json()["brands"][0]["wikidata"] == "Q1205312"
    assert any(x["key"] == "library" for x in c.get("/api/places/categories").json())
    snap = geo.load_map("testville")
    pts = town_points(snap, 25, 12, 1.3)
    csv_text = "name,lat,lon\n" + "\n".join(f"Shop {i},{lat},{lon}" for i, (lon, lat) in enumerate(pts))
    r = c.post("/api/maps/testville/layers", json={"spec": {"type": "file", "label": "Corner shop"}, "sources": ["file"],
                                                  "file_text": csv_text, "file_name": "shops.csv"})
    assert r.status_code == 200, r.text
    import time
    for _ in range(100):
        st = c.get("/api/maps/testville/layers/jobs/file_corner_shop").json()
        if st["state"] != "running":
            break
        time.sleep(0.1)
    assert st["state"] == "done", st
    layers = c.get("/api/maps/testville/layers").json()["layers"]
    assert layers[0]["key"] == "file_corner_shop" and layers[0]["count"] == 25 and "features" not in layers[0]
    r = c.patch("/api/maps/testville/layers/file_corner_shop",
                json={"questions": {"matching": True, "measuring": True, "tentacles": {"enabled": True, "reach_m": 3000}}})
    assert r.json()["questions"]["tentacles"]["reach_m"] == 3000 and "tentacles" in r.json()["quality"]
    payload = c.get("/api/maps/testville").json()
    assert payload["poi_meta"]["file_corner_shop"]["custom"] and len(payload["pois"]["file_corner_shop"]) == 25

    # a game: the advisor ranks questions from the seekers' spot, including the new layer
    r = c.post("/api/lobbies", json={"host_name": "Ana", "name": "t", "sandbox": True})
    key, tok = r.json()["code"], r.json()["token"]
    lob = srv.hub.find(key)
    g = lob.game
    lob.execute(g.host_id, {"type": "update_settings", "settings": {"map_id": "testville", "advisor": True}})
    lob.execute(g.host_id, {"type": "add_bots", "per_team": 1})
    lob.execute(g.host_id, {"type": "join_team", "team": None})
    lob.execute(g.host_id, {"type": "start"})
    seeker_bot = next(p for p in g.players.values() if p.team in g.round.seekers)
    sid = sorted(snap.stations)[5]
    st0 = snap.stations[sid]
    adv = c.post(f"/api/lobbies/{key}/advise", json={"token": tok, "view_as": seeker_bot.id, "pos": [st0["lon"], st0["lat"]]}).json()
    assert adv["best"] and adv["best"][0]["bits"] >= adv["best"][-1]["bits"]
    assert all(abs(sum(o["share"] for o in row["outcomes"]) - 1) < 0.01 for row in adv["best"])
    assert any(r["qid"].endswith("file_corner_shop") for r in
               c.post(f"/api/lobbies/{key}/advise", json={"token": tok, "view_as": seeker_bot.id, "limit": 12,
                                                           "pos": [st0["lon"], st0["lat"]]}).json()["best"]) or adv["checked"] > 20
    assert c.delete("/api/maps/testville/layers/file_corner_shop").json()["ok"]
