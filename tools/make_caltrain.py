"""Build the real 'Caltrain corridor' map (San Francisco to Gilroy) from open data files on disk.

Every input is a real, published dataset that can be fetched without any special host access:

  --gtfs DIR        Caltrain GTFS (Trillium / Caltrain). Mirrored at github.com/davidyen1124/caltrain-mcp
                    under data/gtfs/caltrain-ca-us.
  --counties FILE   California county polygons (GeoJSON, a 'name' property). github.com/codeforamerica/
                    click_that_hood public/data/california-counties.geojson.
  --hoods FILE...   Neighbourhood polygons (GeoJSON, 'name'), e.g. click_that_hood san-francisco.geojson
                    (SF Planning neighbourhoods) and san-jose.geojson.
  --airports FILE   OurAirports JSON (npm package airports-json, data/airports.json).
  --elevation       Also bake an elevation grid from AWS Terrain Tiles (needs s3.amazonaws.com).

Run:  python -m tools.make_caltrain --gtfs ... --counties ... --hoods a.geojson b.geojson --airports ...
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import zipfile
from pathlib import Path

from shapely.geometry import Point, mapping, shape

from tools.admin_tidy import tidy_admin
from shapely.ops import unary_union

from hideseek.geo import Proj, write_map
from hideseek.gtfs import build_transit

MAPS = Path(__file__).resolve().parent.parent / "hideseek" / "maps"
MAP_ID = "caltrain"
COUNTIES = ["San Francisco", "San Mateo", "Santa Clara"]
NEIGHBOURS = ["Alameda", "Contra Costa", "Marin", "Santa Cruz", "San Benito", "Merced", "Stanislaus"]
BBOX = [36.95, -122.56, 37.83, -121.50]          # south, west, north, east
CENTER = (-122.20, 37.45)
REACH_M = 10_000                                   # play area: these counties within 10 km of a station


def zip_dir(d: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(d.glob("*.txt")):
            z.write(f, f.name)
    return buf.getvalue()


def largest(g):
    return max(g.geoms, key=lambda x: x.area) if g.geom_type == "MultiPolygon" else g


def r6(geom):
    """Round coordinates to 6 dp (~10 cm) to keep the snapshot compact."""
    import shapely
    return shapely.set_precision(geom, 1e-6)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gtfs", required=True, type=Path)
    ap.add_argument("--counties", required=True, type=Path)
    ap.add_argument("--hoods", nargs="*", type=Path, default=[])
    ap.add_argument("--airports", type=Path)
    ap.add_argument("--elevation", action="store_true")
    a = ap.parse_args()
    P = Proj(*CENTER)

    # ---- transit (real timetable) -------------------------------------------------------
    feed_info = (a.gtfs / "feed_info.txt").read_text().splitlines()
    transit = build_transit({"caltrain": zip_dir(a.gtfs)}, BBOX, {"train"}, MAPS / f"{MAP_ID}.gtfs.sqlite", log=print)
    st_pts = [Point(P.fwd(s["lon"], s["lat"])) for s in transit["stations"]]

    # ---- counties, play area, shoreline ---------------------------------------------------
    cf = json.loads(a.counties.read_text())["features"]
    by_name = {f["properties"]["name"]: shape(f["geometry"]).buffer(0) for f in cf}
    reach = P.to_ll(unary_union([p.buffer(REACH_M, 32) for p in st_pts]))
    play = largest(unary_union([by_name[c] for c in COUNTIES]).intersection(reach).buffer(0))
    county = []
    for i, c in enumerate(COUNTIES):
        g = largest(by_name[c].intersection(reach))
        county.append({"id": f"county{i + 1}", "name": f"{c} County", "polygon": mapping(r6(g))})
    # shoreline = edge of the three counties that is not shared with another county
    land3 = unary_union([by_name[c] for c in COUNTIES])
    others = unary_union([by_name[n] for n in NEIGHBOURS if n in by_name]).buffer(0.004)
    shore = land3.boundary.difference(others)
    shore = [mapping(r6(g)) for g in getattr(shore, "geoms", [shore]) if g.length > 0.01]

    # ---- neighbourhoods (partial coverage: SF and San Jose) ---------------------------------
    hoods, seen = [], set()
    for f in a.hoods:
        for feat in json.loads(f.read_text())["features"]:
            g = shape(feat["geometry"]).buffer(0).intersection(play)
            if g.is_empty or g.area < 1e-7:
                continue
            nm = feat["properties"]["name"].strip()
            if nm in seen:
                nm = f"{nm} ({f.stem.replace('-', ' ').title()})"
            seen.add(nm)
            hoods.append({"id": f"hood{len(hoods) + 1}", "name": nm, "polygon": mapping(r6(largest(g)))})

    # ---- airports (commercial service, any distance that could matter) ----------------------
    pois = {}
    if a.airports:
        s, w, n, e = BBOX
        rows = json.loads(a.airports.read_text())
        pois["airport"] = [{"id": r["ident"], "name": r["name"], "lon": float(r["longitude_deg"]),
                            "lat": float(r["latitude_deg"]), "iata": r.get("iata_code"),
                            "ele_m": round(float(r["elevation_ft"]) * 0.3048, 1) if r.get("elevation_ft") else None}
                           for r in rows if r.get("scheduled_service") == "yes"
                           and s - 0.3 < float(r["latitude_deg"]) < n + 0.3 and w - 0.3 < float(r["longitude_deg"]) < e + 0.3]

    fi = dict(zip(feed_info[0].split(","), feed_info[1].split(",")))
    data = {
        "id": MAP_ID,
        "name": "Caltrain corridor (real data)",
        "description": f"San Francisco to Gilroy: {len(transit['stations'])} Caltrain stations with the real timetable, "
                       "3 counties, SF and San Jose neighbourhoods, commercial airports.",
        "center": list(CENTER),
        "boundary": mapping(r6(play)),
        "water": [],
        "coastline": shore,
        "lines": transit["lines"],
        "line_geometry": transit["line_geometry"],
        "stations": transit["stations"],
        "pois": pois,
        "admin": tidy_admin({"county": county, "neighbourhood": hoods}),
        "admin_meta": {
            "county": {"label": "County", "source": "LA Times boundaries via Code for America click_that_hood",
                       "color": "#7a5c2e"},
            "neighbourhood": {"label": "Neighbourhood", "source": "SF Planning + City of San José via click_that_hood "
                              "(covers SF and San José only; elsewhere counts as 'outside any')", "color": "#6b5b95"},
        },
        "meta": {
            "source": "real", "frozen_at": dt.date.today().isoformat(), "has_schedules": True,
            "sources": {
                "transit": f"Caltrain GTFS, feed {fi.get('feed_version', '?')}, service {fi.get('feed_start_date')}–{fi.get('feed_end_date')}",
                "counties": "click_that_hood california-counties.geojson (about 200 m precision)",
                "neighbourhoods": "click_that_hood san-francisco.geojson, san-jose.geojson",
                "airports": "OurAirports (public domain) via npm airports-json",
                "coastline": "derived: county edges not shared with a neighbouring county",
            },
        },
    }
    out = write_map(MAP_ID, data)
    print(f"wrote {out}: {len(data['stations'])} stations, {len(data['lines'])} lines, "
          f"{len(county)} counties, {len(hoods)} neighbourhoods, {len(pois.get('airport', []))} airports, "
          f"area {P.to_m(play).area / 1e6:.0f} km²")

    if a.elevation:
        from hideseek.elevation import build_grid, terrain_fetcher
        grid = build_grid(BBOX, terrain_fetcher(), zoom=12, step_m=60)
        grid.save(MAPS / f"{MAP_ID}.elev.npz")
        print("elevation", grid.stats())


if __name__ == "__main__":
    main()
