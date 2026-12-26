"""Add OpenStreetMap places (and neighbourhoods) to an existing frozen map.

    python -m tools.add_osm_places san_jose

Keeps everything else in the map (transit, Census boundaries, water, elevation) and fills:
  * every place layer the questions and curses use (parks, libraries, hospitals, museums, ...);
  * areas keep their outline (parks, golf courses, campuses, zoos, hospitals, stadiums), so
    "nearest park" is measured to its edge and standing inside one counts as being at it;
  * a neighbourhood boundary set (where OSM has them; elsewhere counts as "outside any");
  * bridges and restaurant cuisines, which some curses check.

Places are fetched beyond the play area (12 km, or 80 km for rare kinds such as aquariums), and the
same coverage test as the card maker reports whether the true nearest one is always in the data.
Data © OpenStreetMap contributors, ODbL.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Callable

import shapely
from shapely.geometry import Point, Polygon, mapping, shape

from .osm_build import INFRA_LINE_QUERIES, POI_QUERIES, _relations_to_polys, fetch_tiled
from .poi.sources import from_overpass

Fetch = Callable[[str], dict]
AREA_LAYERS = {"park", "golf_course", "zoo", "amusement_park", "university", "stadium", "hospital",
               "power_plant", "water_treatment", "landfill"}
RARE_LAYERS = {"zoo", "aquarium", "amusement_park", "consulate", "stadium", "golf_course", "university", "mountain",
               "movie_theater", "hospital", "power_plant", "water_treatment", "dam", "landfill"}
NEAR_MARGIN_M, FAR_MARGIN_M = 12_000, 80_000
SKIP = {"airport"}                    # airports come from OurAirports (scheduled commercial service only)
# Kept without an OSM name (most zoos and libraries have one; many fire stations don't). Unnamed power
# plants and water works stay out: they're mostly rooftop solar and well-pump sheds, not landmarks.
UNNAMED_OK = {"zoo", "aquarium", "amusement_park", "golf_course", "museum", "movie_theater", "hospital", "library",
              "consulate", "fire_station", "police", "post_office", "landfill"}
# What an unnamed place is called on cards: "Fire station 12", "Landfill (Dixon Landing Rd)".
UNNAMED_LABEL = {"fire_station": "Fire station", "police": "Police station", "post_office": "Post office",
                 "landfill": "Landfill"}
LINE_MARGIN_M = 12_000
LINE_SIMPLIFY_DEG = 0.00005           # ~5 m: far below any measuring answer's resolution
LINE_TILE_DEG = 0.25                  # full way geometry over a whole metro overloads public mirrors


def _grid(bbox: list[float], step: float) -> list[list[float]]:
    """Split an (s, w, n, e) box into tiles no larger than `step` degrees a side."""
    s, w, n, e = bbox
    rows, cols = max(1, math.ceil((n - s) / step)), max(1, math.ceil((e - w) / step))
    dy, dx = (n - s) / rows, (e - w) / cols
    return [[s + i * dy, w + j * dx, s + (i + 1) * dy, w + (j + 1) * dx] for i in range(rows) for j in range(cols)]


def _bbox(bounds_ll, margin_m):
    w, s, e, n = bounds_ll
    dlat = margin_m / 110_574
    dlon = margin_m / (111_320 * math.cos(math.radians((s + n) / 2)))
    return [s - dlat, w - dlon, n + dlat, e + dlon]


def _bb(b):
    return f"({b[0]:.5f},{b[1]:.5f},{b[2]:.5f},{b[3]:.5f})"


def _fallback_name(label: str, tags: dict) -> str:
    """A readable card name for a place OSM leaves unnamed: its number, else its street, else who runs it."""
    if tags.get("ref"):
        return f"{label} {tags['ref']}"
    where = tags.get("addr:street") or tags.get("operator")
    return f"{label} ({where})" if where else label


def fetch_lines(query: str, bbox: list[float], fetch: Fetch) -> list[dict]:
    """Ways matching `query` inside `bbox`, merged where they meet and simplified, as GeoJSON LineStrings."""
    from shapely.geometry import LineString
    from shapely.ops import linemerge

    elements = []
    for tile in _grid(bbox, LINE_TILE_DEG):
        data = fetch_tiled(lambda b: f"[out:json][timeout:240];({query}{_bb(b)};);out geom;", tile, fetch)
        elements += data.get("elements", [])
    seen, segs = set(), []
    for el in elements:
        pts = [(p["lon"], p["lat"]) for p in el.get("geometry") or [] if p]
        if el.get("type") != "way" or len(pts) < 2 or el["id"] in seen:
            continue
        seen.add(el["id"])
        segs.append(LineString(pts))
    if not segs:
        return []
    merged = linemerge(shapely.MultiLineString(segs))
    out = []
    for part in shapely.get_parts(merged):
        g = shapely.set_precision(part.simplify(LINE_SIMPLIFY_DEG), 1e-6)
        if not g.is_empty and g.length > 0:
            out.append(mapping(g))
    return out


def add_infra_lines(raw: dict, fetch: Fetch, log: Callable[[str], None] = print, keys: list[str] | None = None) -> dict:
    """Return a copy of the map `raw` with freeway and power-line geometry for infrastructure questions."""
    from .geo import Snapshot

    snap = Snapshot(raw)
    bbox = _bbox(shapely.bounds(snap.proj.to_ll(snap.boundary)).tolist(), LINE_MARGIN_M)
    out = dict(raw)
    lines = dict(raw.get("infra_lines") or {})
    for key, q in INFRA_LINE_QUERIES.items():
        if keys and key not in keys:
            continue
        lines[key] = fetch_lines(q, bbox, fetch)
        log(f"  {key}: {len(lines[key])} line pieces")
    out["infra_lines"] = lines
    meta = dict(out.get("meta") or {})
    srcs = dict(meta.get("sources") or {})
    srcs["infra_lines"] = "OpenStreetMap via Overpass (ODbL)"
    meta["sources"] = srcs
    out["meta"] = meta
    return out


def fetch_layer(layer: str, query: str, bbox: list[float], fetch: Fetch) -> list[dict]:
    area = layer in AREA_LAYERS

    def make_query(b: list[float]) -> str:
        parts = "".join(f"{x}{_bb(b)};" for x in query.split(";"))
        return f"[out:json][timeout:240];({parts});out {'geom' if area else 'center'} tags;"

    data = fetch_tiled(make_query, bbox, fetch)
    tags_by = {f"{el['type'][0]}{el['id']}": el.get("tags", {}) for el in data.get("elements", [])}
    feats, seen = [], set()
    for f in from_overpass(data, area=area):
        oid = f["src"].split(":")[1]
        tags = tags_by.get(oid, {})
        if not tags.get("name"):
            if layer not in UNNAMED_OK:
                continue
            if layer in UNNAMED_LABEL:
                f["name"] = _fallback_name(UNNAMED_LABEL[layer], tags)
        key = (f["name"], round(f["lon"], 3), round(f["lat"], 3))
        if key in seen:
            continue
        seen.add(key)
        item = {"id": oid, "name": f["name"], "lon": round(f["lon"], 6), "lat": round(f["lat"], 6)}
        if f.get("geom"):
            g = shapely.set_precision(shape(f["geom"]).simplify(0.00003), 1e-6)
            if not g.is_empty and g.area > 0:
                item["geom"] = mapping(g)
        if f.get("addr"):
            item["addr"] = f["addr"]
        if layer == "restaurant":
            item["cuisine"] = tags.get("cuisine", "")
        if layer == "mountain" and tags.get("ele"):
            try:
                item["ele_m"] = float(str(tags["ele"]).split()[0].replace(",", ""))
            except ValueError:
                pass
        feats.append(item)
    return feats


def add_places(raw: dict, fetch: Fetch, log: Callable[[str], None] = print, layers: list[str] | None = None) -> dict:
    """Return a copy of the map `raw` with OSM places, neighbourhoods and bridges added."""
    from .geo import Snapshot
    from .poi.pipeline import coverage

    snap = Snapshot(raw)
    bounds = shapely.bounds(snap.proj.to_ll(snap.boundary)).tolist()
    out = dict(raw)
    pois = dict(raw.get("pois") or {})
    cov = dict(((raw.get("meta") or {}).get("osm_places") or {}).get("coverage") or {})   # refetching some layers keeps the rest
    for layer, q in POI_QUERIES.items():
        if layer in SKIP or (layers and layer not in layers):
            continue
        margin = FAR_MARGIN_M if layer in RARE_LAYERS else NEAR_MARGIN_M
        bbox = _bbox(bounds, margin)
        feats = fetch_layer(layer, q, bbox, fetch)
        pois[layer] = feats
        if layer in ("bridge", "restaurant"):
            log(f"  {layer}: {len(feats)}")
            continue
        c = coverage(snap, feats, bbox) if feats else {"complete": False}
        inside = sum(1 for f in feats if snap.boundary.covers(Point(snap.proj.fwd(f["lon"], f["lat"]))))
        cov[layer] = {"total": len(feats), "inside": inside, "complete": c["complete"], "margin_m": margin,
                      "areas": sum(1 for f in feats if f.get("geom"))}
        flag = "" if c["complete"] else "  ! nearest may be outside the data"
        log(f"  {layer}: {len(feats)} ({inside} inside the play area, {cov[layer]['areas']} with outlines){flag}")
    out["pois"] = pois

    # neighbourhoods
    if not layers or "neighbourhood" in layers:
        bb = _bb(_bbox(bounds, 0))
        data = fetch(f'[out:json][timeout:240];(rel["place"~"^(neighbourhood|suburb|quarter)$"]{bb};'
                     f'way["place"~"^(neighbourhood|suburb|quarter)$"]{bb};);out geom;')
        polys = _relations_to_polys(data)
        for el in data.get("elements", []):
            g = el.get("geometry") or []
            if el["type"] == "way" and len(g) >= 4 and g[0] == g[-1]:
                polys.append((f"w{el['id']}", el.get("tags", {}).get("name", "?"), Polygon([(p["lon"], p["lat"]) for p in g])))
        bnd_ll = snap.proj.to_ll(snap.boundary)
        regs, seen = [], set()
        for rid, name, poly in polys:
            c = poly.buffer(0).intersection(bnd_ll)
            parts = [p for p in getattr(c, "geoms", [c]) if p.geom_type == "Polygon" and not p.is_empty]
            if not parts or name in seen:
                continue
            g = max(parts, key=lambda p: p.area)
            if snap.proj.to_m(g).area < 1e5:
                continue
            seen.add(name)
            regs.append({"id": f"nb_{rid}", "name": name, "polygon": mapping(shapely.set_precision(g.simplify(0.00005), 1e-6))})
        # overlapping OSM neighbourhoods would make "same neighbourhood?" ambiguous: keep the smaller one
        regs.sort(key=lambda r: shape(r["polygon"]).area)
        kept, taken = [], Polygon()
        for r in regs:
            g = shape(r["polygon"]).difference(taken)
            if g.is_empty or snap.proj.to_m(g).area < 1e5:
                continue
            g = max([p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon"], key=lambda p: p.area)
            kept.append({**r, "polygon": mapping(shapely.set_precision(g, 1e-6))})
            taken = taken.union(g)
        if len(kept) >= 2:
            admin = dict(out.get("admin") or {})
            admin["neighbourhood"] = kept
            out["admin"] = admin
            am = dict(out.get("admin_meta") or {})
            share = snap.proj.to_m(taken.intersection(bnd_ll)).area / snap.boundary.area
            am["neighbourhood"] = {"label": "Neighbourhood", "color": "#6b5b95",
                                   "source": f"OpenStreetMap place polygons (cover {share:.0%} of the map; elsewhere counts as outside any)"}
            out["admin_meta"] = am
        log(f"  neighbourhoods: {len(kept)}")

    meta = dict(out.get("meta") or {})
    meta["osm_places"] = {"fetched_at": dt.date.today().isoformat(), "license": "ODbL, © OpenStreetMap contributors",
                          "coverage": cov}
    srcs = dict(meta.get("sources") or {})
    srcs["places"] = "OpenStreetMap via Overpass (ODbL)"
    meta["sources"] = srcs
    out["meta"] = meta
    return out
