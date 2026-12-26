"""Build the real San José map from public data.

Play area: the City of San José and the nine cities around it (Census city limits, with the
unincorporated county pockets inside them filled in).

| Layer | Source (all public) |
| --- | --- |
| VTA light rail + buses, timetable | VTA GTFS (gtfs.vta.org) |
| BART (Milpitas, Berryessa) | BART GTFS (bart.gov) |
| Caltrain | Caltrain GTFS, mirrored on GitHub (davidyen1124/caltrain-mcp) |
| Cities, ZIP codes, school districts, census tracts, 2026 congressional and state districts | US Census TIGERweb |
| Bay shoreline, lakes and reservoirs, rivers and creeks | US Census TIGERweb hydrography |
| Colleges and universities (campus outlines) | US Census TIGERweb special land use (card-maker layer) |
| Commercial airports | OurAirports (npm airports-json) |
| Elevation | AWS Terrain Tiles (Terrarium), baked to a 60 m grid |
| Parks, libraries, hospitals, museums... | OpenStreetMap via Overpass, with --osm (needs Overpass access) |

    python -m tools.make_san_jose --caltrain <gtfs dir> --vta vta.zip --bart bart.zip --airports airports.json [--osm]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

import shapely
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.ops import unary_union

from tools.admin_tidy import tidy_admin

from hideseek import census
from hideseek.geo import Proj, write_map
from hideseek.gtfs import build_transit

MAPS = Path(__file__).resolve().parent.parent / "hideseek" / "maps"
MAP_ID = "san_jose"
CITIES = ["San Jose", "Santa Clara", "Sunnyvale", "Mountain View", "Milpitas", "Campbell", "Cupertino",
          "Los Gatos", "Monte Sereno", "Saratoga"]
FETCH_BBOX = [37.10, -122.15, 37.50, -121.55]          # south, west, north, east
WATER_MIN_M2 = 20_000                                    # a "body of water" is at least ~2 ha
ADMIN_META = {
    "city":              {"label": "City", "color": "#7a5c2e", "source": "US Census incorporated places"},
    "zip":               {"label": "ZIP code", "color": "#c2561c", "source": "US Census ZIP Code Tabulation Areas (2020)"},
    "elementary_district": {"label": "Elementary school district", "color": "#2f6db5", "source": "US Census school districts (elementary + unified)"},
    "high_school_district": {"label": "High school district", "color": "#3aa357", "source": "US Census school districts (secondary + unified)"},
    "congressional":     {"label": "Congressional district", "color": "#8d63b9", "source": "US Census, 120th Congress"},
    "state_senate":      {"label": "State senate district", "color": "#b3261e", "source": "US Census, 2026 state legislative (upper)"},
    "state_assembly":    {"label": "State assembly district", "color": "#e5352f", "source": "US Census, 2026 state legislative (lower)"},
    "tract":             {"label": "Census tract", "color": "#5e6b7a", "source": "US Census tracts"},
}


def polys(g):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and not p.is_empty]


def r6(g):
    return shapely.set_precision(g, 1e-6)


def admin_set(feats, play, name_of, key, min_share=0.002):
    """Clip regions to the play area; drop slivers (< min_share of the play area)."""
    out = []
    for i, ft in enumerate(feats):
        g = shape(ft["geometry"]).buffer(0).intersection(play)
        ps = [p for p in polys(g) if p.area > 1e-9]
        if not ps:
            continue
        g = MultiPolygon(ps) if len(ps) > 1 else ps[0]
        if g.area < play.area * min_share and key != "tract":
            continue
        out.append({"id": f"{key}{i}", "name": name_of(ft["properties"]), "polygon": mapping(r6(g))})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--caltrain", required=True, type=Path)
    ap.add_argument("--vta", required=True, type=Path)
    ap.add_argument("--bart", required=True, type=Path)
    ap.add_argument("--airports", type=Path)
    ap.add_argument("--osm", action="store_true", help="also fetch places from OpenStreetMap (Overpass)")
    ap.add_argument("--no-elevation", action="store_true")
    a = ap.parse_args()
    log = print

    # ---- play area: the cities, with unincorporated pockets inside them filled ------------------
    cities = census.query("city", FETCH_BBOX, where="STATE='06'")
    picked = [f for f in cities if f["properties"]["BASENAME"] in CITIES]
    missing = set(CITIES) - {f["properties"]["BASENAME"] for f in picked}
    assert not missing, missing
    # close the hairline gaps between neighbouring city limits (~60 m; shapes are in degrees here)
    union = unary_union([shape(f["geometry"]).buffer(0) for f in picked]).buffer(0.0006).buffer(-0.0006)
    main_poly = max(polys(union), key=lambda p: p.area)
    play = Polygon(main_poly.exterior)                     # drop holes = county pockets become playable
    s, w, n, e = play.bounds[1], play.bounds[0], play.bounds[3], play.bounds[2]
    bbox = [s - 0.01, w - 0.01, n + 0.01, e + 0.01]
    center = ((w + e) / 2, (s + n) / 2)
    P = Proj(*center)
    log(f"Play area: {len(picked)} cities, {P.to_m(play).area / 1e6:.0f} km²")

    # ---- transit --------------------------------------------------------------------------------
    import io
    import zipfile

    def zip_dir(d: Path) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(d.glob("*.txt")):
                z.write(f, f.name)
        return buf.getvalue()

    feeds = {"vta": a.vta.read_bytes(), "bart": a.bart.read_bytes(), "caltrain": zip_dir(a.caltrain)}
    transit = build_transit(feeds, bbox, {"light_rail", "train", "subway", "bus"}, MAPS / f"{MAP_ID}.gtfs.sqlite", log=log)
    log(f"Transit: {len(transit['stations'])} stations/stops, {len(transit['lines'])} lines")

    # ---- boundary sets --------------------------------------------------------------------------
    nm = lambda p: (p.get("BASENAME") or p.get("NAME") or "?").strip()
    admin = {"city": admin_set(picked, play, lambda p: p["BASENAME"], "city")}
    zips = census.query("zip", bbox)
    admin["zip"] = admin_set(zips, play, lambda p: p.get("ZCTA5") or p.get("BASENAME") or p.get("NAME"), "zip")
    uni = census.query("school_unified", bbox, where="STATE='06'")
    elem = census.query("school_elementary", bbox, where="STATE='06'")
    sec = census.query("school_secondary", bbox, where="STATE='06'")
    admin["elementary_district"] = admin_set(uni + elem, play, nm, "elem")
    admin["high_school_district"] = admin_set(uni + sec, play, nm, "hsd")
    for key, kind in (("congressional", "congressional"), ("state_senate", "state_senate"), ("state_assembly", "state_assembly")):
        admin[key] = admin_set(census.query(kind, bbox, where="STATE='06'"), play, lambda p: p.get("NAME") or p.get("BASENAME"), key)
    admin["tract"] = admin_set(census.query("tract", bbox, where="STATE='06'", simplify_deg=0.0001), play,
                               lambda p: p.get("NAME") or f"Tract {p.get('TRACT')}", "tract")
    admin = {k: v for k, v in admin.items() if len(v) >= 2}
    for k, v in admin.items():
        log(f"  {ADMIN_META[k]['label']}: {len(v)} areas")

    # ---- water: Bay shoreline, lakes and reservoirs, rivers and creeks --------------------------
    wa = census.query("water_area", bbox)
    water, bay = [], []
    for ft in wa:
        g = shape(ft["geometry"]).buffer(0)
        mt = ft["properties"].get("MTFCC")
        if mt in ("H2051", "H2053"):                       # bay / estuary, ocean
            bay.append(g)
        if mt in ("H2030", "H2040", "H2051") and P.to_m(g).area >= WATER_MIN_M2:
            water.append(g)
    coast = unary_union(bay).boundary.intersection(play.buffer(0.05)) if bay else None
    coastline = [mapping(r6(g)) for g in getattr(coast, "geoms", [coast]) if coast is not None and g.length > 0.002] if coast else []
    wl = census.query("water_line", bbox, simplify_deg=0.0001)
    # named streams and rivers (H3010); sloughs and canals are left out
    rivers = [mapping(r6(shape(f["geometry"]))) for f in wl
              if (f["properties"].get("NAME") or "").strip() and f["properties"].get("MTFCC") == "H3010"]
    log(f"Water: {len(water)} bodies ≥ 2 ha, Bay shoreline {'yes' if coastline else 'no'}, {len(rivers)} named river/creek segments")

    # ---- places ---------------------------------------------------------------------------------
    pois = {}
    if a.airports:
        rows = json.loads(a.airports.read_text())
        pois["airport"] = [{"name": r["name"], "lon": float(r["longitude_deg"]), "lat": float(r["latitude_deg"]),
                            "iata": r.get("iata_code")} for r in rows
                           if r.get("scheduled_service") == "yes" and s - 0.5 < float(r["latitude_deg"]) < n + 0.5
                           and w - 0.5 < float(r["longitude_deg"]) < e + 0.5]

    data = {
        "id": MAP_ID, "name": "San José (real data)",
        "description": f"San José and 9 neighbouring cities: {sum(1 for x in transit['stations'] if 'bus' not in x['modes'] or len(x['modes']) > 1)} "
                       "rail stations (VTA light rail, Caltrain, BART) with real timetables, VTA buses, ZIP codes, "
                       "school districts, 2026 districts, census tracts, creeks, the Bay, elevation.",
        "center": list(center), "boundary": mapping(r6(play)),
        "water": [mapping(r6(g)) for g in water], "coastline": coastline, "rivers": rivers,
        "lines": transit["lines"], "line_geometry": transit["line_geometry"], "stations": transit["stations"],
        "pois": pois, "admin": tidy_admin(admin), "admin_meta": {k: ADMIN_META[k] for k in admin},
        "meta": {"source": "real", "frozen_at": dt.date.today().isoformat(), "has_schedules": True, "sources": {
            "transit": "VTA GTFS, BART GTFS (official feeds); Caltrain GTFS (GitHub mirror)",
            "boundaries": "US Census Bureau TIGERweb (current vintage), public domain",
            "water": "US Census Bureau TIGERweb hydrography",
            "airports": "OurAirports (public domain)",
            "elevation": "AWS Terrain Tiles (Mapzen Terrarium; SRTM, NED and others)"}},
    }
    out = write_map(MAP_ID, data)
    log(f"Wrote {out.name} ({out.stat().st_size // 1024} KB)")
    if a.osm:
        from tools.add_osm_places import main as add_osm_places
        add_osm_places(MAP_ID)

    if not a.no_elevation:
        from hideseek.elevation import build_grid, terrain_fetcher
        grid = build_grid(bbox, terrain_fetcher(), zoom=12, step_m=60, log=log)
        grid.save(MAPS / f"{MAP_ID}.elev.npz")
        log(f"Elevation {grid.stats()}")


if __name__ == "__main__":
    main()
