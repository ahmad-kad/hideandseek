"""Extend the frozen San José map north through Palo Alto.

The shipped play area is ten cities ending at Mountain View. This adds Palo Alto,
Los Altos and Los Altos Hills (Census places), the Caltrain stops at California
Avenue and Palo Alto, and the boundary layers for the new land. It keeps the
previous files as *.bak.

    python -m tools.extend_palo_alto
"""
from __future__ import annotations

import shutil
import sqlite3

import shapely
from shapely.geometry import Point, mapping, shape
from shapely.ops import unary_union

from hideseek import census, gtfs
from hideseek.geo import MAPS_DIR, Proj, read_map, write_map
from tools.admin_tidy import tidy_admin
from tools.make_san_jose import ADMIN_META, admin_set, r6

NEW_CITIES = ["Palo Alto", "Los Altos", "Los Altos Hills"]
# south, west, north, east — the gap between Mountain View and the Palo Alto city limit
FETCH = [37.32, -122.22, 37.50, -122.02]
RAIL = (("california_ave", "California Avenue", "g8"), ("palo_alto", "Palo Alto", "g9"))
COVER = ("zip", "elementary_district", "high_school_district", "congressional", "tract")


def main() -> None:
    data = read_map("san_jose")
    if any(a["name"] == "Palo Alto" for a in data["admin"].get("city", [])):
        print("San José map already includes Palo Alto")
        _ensure_elevation(data)
        return

    cities = census.query("city", FETCH, where="STATE='06'")
    picked = [f for f in cities if f["properties"].get("BASENAME") in NEW_CITIES]
    missing = set(NEW_CITIES) - {f["properties"].get("BASENAME") for f in picked}
    if missing:
        raise SystemExit(f"Census did not return {', '.join(sorted(missing))}")

    old = shape(data["boundary"])
    fresh = unary_union([shape(f["geometry"]).buffer(0) for f in picked])
    play = unary_union([old, fresh]).buffer(0.0005).buffer(-0.0005)
    play = max((p for p in getattr(play, "geoms", [play]) if p.geom_type == "Polygon"), key=lambda p: p.area)
    play = shapely.geometry.Polygon(play.exterior)
    added = play.difference(old.buffer(-0.0008))
    if added.is_empty:
        raise SystemExit("New cities did not extend the play area")

    s, w, n, e = added.bounds[1], added.bounds[0], added.bounds[3], added.bounds[2]
    bbox = [s - 0.02, w - 0.02, n + 0.02, e + 0.02]
    nm = lambda p: (p.get("BASENAME") or p.get("NAME") or "?").strip()
    layers = {
        "city": (picked, lambda p: p["BASENAME"]),
        "zip": (census.query("zip", bbox), lambda p: p.get("ZCTA5") or p.get("BASENAME") or p.get("NAME")),
        "elementary_district": (census.query("school_unified", bbox, where="STATE='06'") + census.query("school_elementary", bbox, where="STATE='06'"), nm),
        "high_school_district": (census.query("school_unified", bbox, where="STATE='06'") + census.query("school_secondary", bbox, where="STATE='06'"), nm),
        "congressional": (census.query("congressional", bbox, where="STATE='06'"), nm),
        "state_senate": (census.query("state_senate", bbox, where="STATE='06'"), nm),
        "state_assembly": (census.query("state_assembly", bbox, where="STATE='06'"), nm),
        "tract": (census.query("tract", bbox, where="STATE='06'", simplify_deg=0.00015), lambda p: p.get("NAME") or f"Tract {p.get('TRACT')}"),
    }
    for key, (feats, name_of) in layers.items():
        extra = admin_set(feats, added, name_of, f"pa{key}", min_share=0.001)
        print(f"  {key}: +{len(extra)}")
        data["admin"].setdefault(key, []).extend(extra)
        if key in ADMIN_META:
            data.setdefault("admin_meta", {}).setdefault(key, ADMIN_META[key])
    # regions crossing the seam came back a second time: merge them into the originals
    data["admin"] = tidy_admin(data["admin"])

    center = data["center"]
    P = Proj(*center)
    play_m = P.to_m(play)

    def cover(key: str) -> float:
        geoms = [P.to_m(shape(a["polygon"])) for a in data["admin"].get(key, [])]
        if not geoms:
            return 0.0
        return unary_union(geoms).intersection(play_m).area / play_m.area

    short = {k: round(cover(k), 3) for k in COVER}
    print("coverage", short, "km2", round(play_m.area / 1e6, 1))
    bad = {k: v for k, v in short.items() if v < 0.97}
    if bad:
        raise SystemExit(f"New play area is not covered well enough to keep the map checks: {bad}")

    ct = read_map("caltrain")
    ct_stations = {s["id"]: s for s in ct["stations"]}
    by_name = {}
    have_ids = {s["id"] for s in data["stations"]}
    for s in data["stations"]:
        if "train" in s.get("modes", []):
            by_name.setdefault(s["name"], s["id"])
    for sid, name, _old in RAIL:
        if sid in have_ids:
            by_name[name] = sid
            continue
        src_st = next(s for s in ct["stations"] if s["name"] == name)
        data["stations"].append({"id": sid, "name": name, "lon": src_st["lon"], "lat": src_st["lat"], "modes": ["train"]})
        by_name[name] = sid
        print(f"station {name} {src_st['lat']:.5f}, {src_st['lon']:.5f}")

    ct_lines = {ln["id"]: ln for ln in ct["lines"]}
    for ln in data["lines"]:
        if ln.get("agency") != "caltrain":
            continue
        full = ct_lines.get(ln["id"])
        if not full:
            continue
        ordered = []
        for stop in full["stations"]:
            iid = by_name.get(ct_stations[stop]["name"])
            if iid and iid not in ordered:
                ordered.append(iid)
        if len(ordered) >= 2:
            ln["stations"] = ordered
        geom = (ct.get("line_geometry") or {}).get(ln["id"])
        if geom:
            clipped = shape(geom).intersection(play.buffer(0.01))
            if not clipped.is_empty:
                data.setdefault("line_geometry", {})[ln["id"]] = mapping(r6(clipped))

    data["boundary"] = mapping(r6(play))
    data["name"] = "San José to Palo Alto"
    data["description"] = (
        "San José through Palo Alto: VTA light rail, Caltrain (including California Avenue and Palo Alto) "
        "and BART, with timetables, Census areas, creeks, the Bay and elevation. "
        "Los Altos and Los Altos Hills are in the play area between Cupertino and Palo Alto."
    )
    if not any(Point(s["lon"], s["lat"]).within(play) for s in data["stations"] if s["id"] == "palo_alto"):
        raise SystemExit("Palo Alto station fell outside the new play area")

    _copy_departures(data["lines"])
    out = write_map("san_jose", data, backup=True)
    print(f"Wrote {out.name} ({out.stat().st_size // 1024} KB)")
    _ensure_elevation(data)


def _ensure_elevation(data: dict) -> None:
    """The shipped grid stops in Mountain View. Palo Alto is west of it, and a sea-level
    answer off the grid does not match the carve."""
    from hideseek.elevation import ElevationGrid, terrain_fetcher

    path = MAPS_DIR / "san_jose.elev.npz"
    grid = ElevationGrid.load(path)
    if grid is None:
        print("No elevation grid to extend")
        return
    minx, miny, maxx, maxy = shape(data["boundary"]).bounds
    pad = 0.01
    grown = grid.extend_to(minx - pad, miny - pad, maxx + pad, maxy + pad, terrain_fetcher())
    if grown is grid:
        print(f"Elevation already covers the play area {grid.stats()}")
        return
    bak = path.with_name("san_jose.elev.npz.bak")
    if not bak.exists():
        shutil.copy(path, bak)
    grown.save(path)
    print("Elevation", grown.stats())


def _copy_departures(lines: list[dict]) -> None:
    """Palo Alto and California Avenue already have rows in the Caltrain timetable db."""
    ct_path, sj_path = MAPS_DIR / "caltrain.gtfs.sqlite", MAPS_DIR / "san_jose.gtfs.sqlite"
    for path in (ct_path, sj_path):
        gtfs.unpack(path)
        gtfs.upgrade(path)
    ct = sqlite3.connect(ct_path)
    sj = sqlite3.connect(sj_path)
    have = {r[0] for r in sj.execute("SELECT service_id FROM services")}
    sj.execute("BEGIN")
    for ln in lines:
        if ln.get("agency") != "caltrain":
            continue
        rid = ln["id"].replace("_", ":", 1)
        sj.execute("DELETE FROM route_stops WHERE route_id=?", (rid,))
        sj.executemany("INSERT INTO route_stops VALUES (?,?,?)", [(rid, i, sid) for i, sid in enumerate(ln["stations"])])
    for sid, _name, old in RAIL:
        if sj.execute("SELECT COUNT(*) FROM departures WHERE station_id=?", (sid,)).fetchone()[0]:
            continue
        rows = ct.execute(
            "SELECT t.route_id, t.headsign, t.service_id, d.minute, t.trip_id FROM departures d "
            "JOIN trips t ON t.trip=d.trip WHERE d.station_id=?", (old,)
        ).fetchall()
        # The Caltrain snapshot references a few services it never stored. Keep the ones this map can run.
        rows = [r for r in rows if r[2] in have]
        if not rows:
            print(f"  timetable for {sid} skipped (no known service)")
            continue
        trips = dict(sj.execute("SELECT trip_id, trip FROM trips"))
        for route_id, headsign, service_id, _minute, trip_id in rows:
            if trip_id not in trips:
                trips[trip_id] = sj.execute("INSERT INTO trips(trip_id, route_id, headsign, service_id) VALUES (?,?,?,?)",
                                            (trip_id, route_id, headsign, service_id)).lastrowid
        sj.executemany("INSERT OR IGNORE INTO departures VALUES (?,?,?)", [(sid, r[3], trips[r[4]]) for r in rows])
        print(f"  {len(rows)} departures -> {sid}")
    # Stop lists follow the updated Caltrain lines in the map, written by the caller via route ids.
    sj.commit()
    sj.close()
    ct.close()
    gtfs.pack(sj_path)


if __name__ == "__main__":
    main()
