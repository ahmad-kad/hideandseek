"""Build a frozen map snapshot for a real place.

Sources (all fetched on your machine at build time):
  * transit: official GTFS feeds (stations, lines, track shapes, timetables), or OpenStreetMap if no feeds
  * places and city/county/neighbourhood borders: OpenStreetMap via Overpass (© OpenStreetMap contributors, ODbL)
  * congressional and state legislative districts: US Census TIGERweb (public domain)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import re
import sys
import time
from typing import Callable

import httpx
from shapely.geometry import LineString, Point, Polygon, box, mapping, shape
from shapely.ops import linemerge, polygonize, unary_union

from .geo import MAPS_DIR, Proj, write_map
from .gtfs import SV_FEEDS, build_transit, download

OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
if os.environ.get("HIDESEEK_OVERPASS"):          # e.g. a mirror that works from your network, tried first
    OVERPASS_URLS.insert(0, os.environ["HIDESEEK_OVERPASS"])
OVERPASS_ATTEMPTS = 8
BACKOFF_BASE_S, BACKOFF_CAP_S = 2.0, 60.0
SPLIT_DEPTH = 3                                  # a too-heavy query is retried as 4, then 16, then 64 tiles
TIGER_LEGISLATIVE = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Legislative/MapServer"

PRESETS: dict[str, dict] = {
    "silicon_valley": {
        "id": "silicon_valley",
        "name": "Silicon Valley (VTA, Caltrain, BART)",
        "description": "Real streets, Palo Alto to South San Jose. VTA light rail and buses, Caltrain, BART, with timetables.",
        "bbox": [37.225, -122.175, 37.455, -121.780],      # south, west, north, east
        "feeds": SV_FEEDS,
        "modes": ["light_rail", "train", "subway", "bus"],
        "networks": ["VTA", "Valley Transportation", "Caltrain", "BART", "Bay Area Rapid Transit"],
        "osm_admin": {"county": "6", "city": "8"},
        "neighbourhoods": True,
        "tiger": {"congressional": 0, "state_senate": 1, "state_assembly": 2},
        "elevation": True,
    },
}

ADMIN_META = {
    "county": {"label": "County", "source": "OpenStreetMap", "color": "#7a5c2e"},
    "city": {"label": "City", "source": "OpenStreetMap", "color": "#1f4e9c"},
    "neighbourhood": {"label": "Neighbourhood", "source": "OpenStreetMap", "color": "#6b5b95"},
    "congressional": {"label": "Congressional district", "source": "US Census TIGERweb (119th Congress)", "color": "#c8102e"},
    "state_senate": {"label": "State senate district", "source": "US Census TIGERweb (2024)", "color": "#2e7d4f"},
    "state_assembly": {"label": "State assembly district", "source": "US Census TIGERweb (2024)", "color": "#c99a06"},
}

POI_QUERIES = {
    # official question layers
    "airport": 'nwr["aeroway"="aerodrome"]["iata"]',
    "park": 'nwr["leisure"="park"]["name"]',
    "amusement_park": 'nwr["tourism"="theme_park"]',
    "zoo": 'nwr["tourism"="zoo"]',
    "aquarium": 'nwr["tourism"="aquarium"]',
    "golf_course": 'nwr["leisure"="golf_course"]',
    "museum": 'nwr["tourism"="museum"]',
    "movie_theater": 'nwr["amenity"="cinema"]',
    "hospital": 'nwr["amenity"="hospital"]',
    "library": 'nwr["amenity"="library"]',
    "consulate": 'nwr["diplomatic"~"consulate"]',
    "mountain": 'node["natural"="peak"]["name"]',
    # card and house-rule layers
    "landmark": 'nwr["tourism"="attraction"]["name"];nwr["historic"~"^(monument|memorial|castle|building|landmark)$"]["name"]',
    "bridge": 'way["bridge"="yes"]["name"]["highway"]',
    "restaurant": 'nwr["amenity"="restaurant"]["cuisine"]["name"]',
    "place_of_worship": 'nwr["amenity"="place_of_worship"]["name"]',
    "stadium": 'nwr["leisure"="stadium"]["name"]',
    "university": 'nwr["amenity"="university"]["name"]',
    # infrastructure questions
    "fire_station": 'nwr["amenity"="fire_station"]',
    "police": 'nwr["amenity"="police"]',
    "post_office": 'nwr["amenity"="post_office"]',
    "power_plant": 'nwr["power"="plant"]',
    "substation": 'nwr["power"="substation"]["name"]',
    "water_treatment": 'nwr["man_made"="wastewater_plant"];nwr["man_made"="water_works"]',
    "dam": 'nwr["waterway"="dam"]["name"]',
    "landfill": 'nwr["landuse"="landfill"]',
}

# Line targets for infrastructure questions: key in the map's `infra_lines` -> Overpass way filter.
INFRA_LINE_QUERIES = {
    "freeway": 'way["highway"="motorway"]',
    "power_line": 'way["power"="line"]',
}
PALETTE = ["#2f6f7e", "#8a5a2b", "#6b5b95", "#b5651d", "#4f7942", "#9c2f4f", "#3d5a80", "#7a7d2b"]

Log = Callable[[str], None]


class OverpassTooBig(RuntimeError):
    """The server gave up on the query itself (timeout, memory): retrying it whole won't help, splitting will."""


class _Mirrors:
    """Which Overpass mirror to try next. The last one that answered is kept first (most public
    mirrors refuse or rate-limit some networks outright, so a working one is worth sticking to);
    a failing one sits out an exponentially growing cooldown instead of being hit every round."""

    def __init__(self, urls: list[str]):
        self.urls = list(urls)
        self.fails = {u: 0 for u in self.urls}
        self.until = {u: 0.0 for u in self.urls}

    def pick(self) -> str:
        now = time.monotonic()
        ready = [u for u in self.urls if self.until[u] <= now]
        return ready[0] if ready else min(self.urls, key=self.until.__getitem__)

    def wait_s(self, url: str) -> float:
        return max(0.0, self.until[url] - time.monotonic())

    def ok(self, url: str) -> None:
        self.fails[url] = 0
        self.until[url] = 0.0
        self.urls.remove(url)
        self.urls.insert(0, url)

    def bad(self, url: str, retry_after: float | None = None) -> None:
        self.fails[url] += 1
        backoff = min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2 ** (self.fails[url] - 1)) * random.uniform(0.8, 1.2)
        self.until[url] = time.monotonic() + max(backoff, retry_after or 0.0)


MIRRORS = _Mirrors(OVERPASS_URLS)
_TOO_BIG = ("timed out", "out of memory", "runtime limit")


def _retry_after(r: httpx.Response) -> float | None:
    try:
        return float(r.headers.get("Retry-After", ""))
    except ValueError:
        return None


def overpass_fetch(query: str, mirrors: _Mirrors = MIRRORS, sleep: Callable[[float], None] = time.sleep) -> dict:
    """POST an Overpass query. Empty or HTML bodies (rate-limit pages) are retried on the next
    mirror, not parsed. Raises OverpassTooBig when the server rejects the query's size."""
    last = "no response"
    for _ in range(OVERPASS_ATTEMPTS):
        url = mirrors.pick()
        sleep(mirrors.wait_s(url))
        try:
            r = httpx.post(url, data={"data": query}, timeout=240, headers={"User-Agent": "hide-seek-atlas/0.4"})
            if r.status_code in (406, 429, 502, 503, 504):
                last = f"HTTP {r.status_code} from {url}"
                mirrors.bad(url, _retry_after(r))
                continue
            r.raise_for_status()
            text = (r.text or "").lstrip()
            if not text or text[0] not in "{[":
                last = f"non-JSON from {url} ({text[:80]!r})"
                mirrors.bad(url)
                continue
            data = json.loads(text)
            if not isinstance(data, dict):
                last = f"unexpected JSON from {url}"
                mirrors.bad(url)
                continue
            remark = str(data.get("remark") or "")
            if any(s in remark.lower() for s in _TOO_BIG):
                mirrors.ok(url)                  # the mirror is fine; the query is the problem
                raise OverpassTooBig(remark[:180])
            if remark and "elements" not in data:
                last = remark[:180]
                mirrors.bad(url)
                continue
            mirrors.ok(url)
            return data
        except (httpx.HTTPError, ValueError) as e:
            last = f"{type(e).__name__}: {e}"
            mirrors.bad(url)
    raise RuntimeError(f"Overpass failed repeatedly ({last}). Try again in a few minutes.")


def fetch_tiled(make_query: Callable[[list[float]], str], bbox: list[float], fetch=overpass_fetch,
                depth: int = SPLIT_DEPTH) -> dict:
    """Run `make_query(bbox)`; if the server finds it too heavy, run it on the four quarters of
    the box instead (recursively) and merge, keeping each element once. Elements crossing a
    tile edge come back whole from every tile they touch, so merging by id loses nothing."""
    try:
        return fetch(make_query(bbox))
    except OverpassTooBig:
        if depth <= 0:
            raise
    s, w, n, e = bbox
    ms, mw = (s + n) / 2, (w + e) / 2
    seen, elements = set(), []
    for tile in ([s, w, ms, mw], [s, mw, ms, e], [ms, w, n, mw], [ms, mw, n, e]):
        for el in fetch_tiled(make_query, tile, fetch, depth - 1).get("elements", []):
            key = (el.get("type"), el.get("id"))
            if key not in seen:
                seen.add(key)
                elements.append(el)
    return {"elements": elements}


def tiger_fetch(layer: int, bbox: list[float]) -> dict:
    s, w, n, e = bbox
    params = {"where": "1=1", "geometry": f"{w},{s},{e},{n}", "geometryType": "esriGeometryEnvelope", "inSR": "4326",
              "spatialRel": "esriSpatialRelIntersects", "outFields": "NAME,BASENAME", "returnGeometry": "true",
              "outSR": "4326", "f": "geojson"}
    r = httpx.get(f"{TIGER_LEGISLATIVE}/{layer}/query", params=params, timeout=120)
    r.raise_for_status()
    return r.json()


def _mode_of(tags: dict) -> str | None:
    st = tags.get("station", "")
    if tags.get("disused") or tags.get("usage") == "tourism":
        return None
    if st in ("light_rail", "subway", "train"):
        return st
    if tags.get("light_rail") == "yes" or tags.get("railway") == "tram_stop":
        return "light_rail"
    if tags.get("subway") == "yes":
        return "subway"
    if tags.get("railway") in ("station", "halt") or tags.get("train") == "yes":
        return "train"
    if tags.get("highway") == "bus_stop":
        return "bus"
    return None


def _norm(name: str) -> str:
    n = re.sub(r"\b(station|caltrain|bart|vta|light rail|transit center)\b", "", name.lower())
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def _clip_poly(geom, bnd):
    g = geom.intersection(bnd)
    if g.is_empty:
        return None
    if g.geom_type == "Polygon":
        return g
    polys = [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]
    return max(polys, key=lambda p: p.area) if polys else None


def osm_transit(spec, fetch, log, bnd, proj, bb) -> dict:
    """Fallback when no GTFS feeds: stations and lines from OSM."""
    modes = set(spec.get("modes", ["light_rail", "train", "subway"]))
    data = fetch(f'[out:json][timeout:180];(node["railway"~"^(station|halt|tram_stop)$"]{bb};'
                 f'node["public_transport"="station"]{bb};);out tags;')
    stations = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        m = _mode_of(tags)
        if not tags.get("name") or m not in modes:
            continue
        p = Point(proj.fwd(el["lon"], el["lat"]))
        if any(_norm(x["name"]) == _norm(tags["name"]) and Point(proj.fwd(x["lon"], x["lat"])).distance(p) < 400 for x in stations):
            continue
        stations.append({"id": f"n{el['id']}", "name": tags["name"].replace(" Station", ""), "lon": el["lon"], "lat": el["lat"],
                         "modes": [m], "lines": []})
    rts = "|".join(sorted(modes | ({"tram"} if "light_rail" in modes else set())))
    data = fetch(f'[out:json][timeout:240];rel["route"~"^({rts})$"]{bb};out body;>;out skel qt;')
    nodes = {el["id"]: (el["lon"], el["lat"]) for el in data.get("elements", []) if el["type"] == "node"}
    ways = {el["id"]: el.get("nodes", []) for el in data.get("elements", []) if el["type"] == "way"}
    st_m = {x["id"]: Point(proj.fwd(x["lon"], x["lat"])) for x in stations}
    groups: dict[str, dict] = {}
    nets = [x.lower() for x in spec.get("networks", [])]
    for el in data.get("elements", []):
        if el["type"] != "relation":
            continue
        tags = el.get("tags", {})
        hay = " ".join(tags.get(k, "") for k in ("network", "operator", "name")).lower()
        if nets and not any(nn in hay for nn in nets):
            continue
        net = tags.get("network") or tags.get("operator") or "Line"
        key = f"{net}|{tags.get('colour') or tags.get('ref') or tags.get('name', '')}".lower()
        segs = [LineString([proj.fwd(*nodes[i]) for i in ways[m["ref"]] if i in nodes]) for m in el.get("members", [])
                if m["type"] == "way" and m["ref"] in ways and len([i for i in ways[m["ref"]] if i in nodes]) >= 2]
        if not segs:
            continue
        g = groups.setdefault(key, {"net": net, "colour": tags.get("colour"), "name": tags.get("name", ""), "geoms": []})
        g["geoms"].extend(segs)
    lines, geoms = [], {}
    bnd_m = proj.to_m(bnd)
    for i, (key, g) in enumerate(sorted(groups.items())):
        u = unary_union(g["geoms"])
        geom = (linemerge(u) if u.geom_type == "MultiLineString" else u).intersection(bnd_m)
        sts = [sid for sid, p in st_m.items() if geom.distance(p) < 80]
        if geom.is_empty or len(sts) < 2:
            continue
        lid = f"l{i + 1}"
        col = g["colour"] if g["colour"] and g["colour"].startswith("#") else PALETTE[i % len(PALETTE)]
        lines.append({"id": lid, "name": g["name"].split(":")[0] or g["net"], "color": col, "stations": sts, "mode": "train"})
        geoms[lid] = mapping(proj.to_ll(geom.simplify(8)))
    used = {s for l in lines for s in l["stations"]}
    stations = [x for x in stations if x["id"] in used] if lines else stations
    for x in stations:
        x["lines"] = [l["id"] for l in lines if x["id"] in l["stations"]]
    return {"stations": stations, "lines": lines, "line_geometry": geoms}


def build(spec: dict, fetch=overpass_fetch, tiger=tiger_fetch, get=None, log: Log = print, write: bool = True,
          terrain=None) -> dict:
    s, w, n, e = spec["bbox"]
    bb = f"({s},{w},{n},{e})"
    bnd = box(w, s, e, n)
    proj = Proj((w + e) / 2, (s + n) / 2)
    get = get or (lambda url: download(url, log))

    # ---- transit
    if spec.get("feeds"):
        blobs = {}
        for k, url in spec["feeds"].items():
            try:
                blobs[k] = get(url)
            except Exception as ex:  # noqa: BLE001 - one agency down shouldn't kill the build
                log(f"  ! {k} feed failed: {ex}")
        if not blobs:
            raise RuntimeError("No GTFS feed could be downloaded")
        db_path = MAPS_DIR / f"{spec['id']}.gtfs.sqlite" if write else None
        transit = build_transit(blobs, spec["bbox"], set(spec.get("modes", [])), db_path, log)
    else:
        log("Stations and lines (OpenStreetMap)…")
        transit = osm_transit(spec, fetch, log, bnd, proj, bb)
    if len(transit["stations"]) < 3:
        raise RuntimeError("Fewer than 3 stations found; check the area and modes")

    # ---- places
    pois = {}
    for layer, q in POI_QUERIES.items():
        log(f"Places: {layer.replace('_', ' ')}…")
        parts = "".join(f"{x}{bb};" for x in q.split(";"))
        data = fetch(f"[out:json][timeout:180];({parts});out center tags;")
        items, seen = [], set()
        for el in data.get("elements", []):
            tags = el.get("tags", {})
            name = tags.get("name")
            c = (el.get("lon"), el.get("lat")) if el["type"] == "node" else ((el.get("center") or {}).get("lon"), (el.get("center") or {}).get("lat"))
            if not name or c[0] is None or not bnd.contains(Point(c)):
                continue
            key = (name, round(c[0], 3), round(c[1], 3))
            if key in seen:
                continue
            seen.add(key)
            item = {"id": f"{el['type'][0]}{el['id']}", "name": name, "lon": round(c[0], 6), "lat": round(c[1], 6)}
            if layer == "restaurant":
                item["cuisine"] = tags.get("cuisine", "")
            if layer == "mountain" and tags.get("ele"):
                try:
                    item["ele_m"] = float(str(tags["ele"]).split()[0])
                except ValueError:
                    pass
            items.append(item)
        pois[layer] = items
        log(f"  {len(items)}")

    # ---- water & coastline
    log("Water and coastline…")
    water = []
    for el in fetch(f'[out:json][timeout:180];way["natural"="water"]{bb};out geom;').get("elements", []):
        g = el.get("geometry") or []
        if len(g) >= 4 and g[0] == g[-1]:
            poly = Polygon([(p["lon"], p["lat"]) for p in g])
            if poly.is_valid and proj.to_m(poly).area >= 50_000:
                c = _clip_poly(poly, bnd)
                if c is not None:
                    water.append(mapping(c))
    coast = []
    for el in fetch(f'[out:json][timeout:180];way["natural"="coastline"]{bb};out geom;').get("elements", []):
        g = el.get("geometry") or []
        if len(g) >= 2:
            ln = LineString([(p["lon"], p["lat"]) for p in g]).intersection(bnd)
            for part in getattr(ln, "geoms", [ln]):
                if part.geom_type == "LineString" and not part.is_empty:
                    coast.append(mapping(part))

    # ---- boundary sets
    admin, meta = {}, {}

    def add_regions(key, raw_regions):
        regs = []
        for rid, name, poly in raw_regions:
            c = _clip_poly(poly, bnd)
            if c is None or proj.to_m(c).area < 2e5:
                continue
            regs.append({"id": rid, "name": name, "polygon": mapping(c.simplify(0.0002))})
        if len(regs) >= 2:
            admin[key] = regs
            meta[key] = {**ADMIN_META.get(key, {"label": key.title(), "source": "OpenStreetMap", "color": "#555555"}), "count": len(regs)}
        log(f"  {key}: {len(regs)}")

    for key, lvl in spec.get("osm_admin", {}).items():
        log(f"Borders: {key} (OSM admin level {lvl})…")
        data = fetch(f'[out:json][timeout:240];rel["boundary"="administrative"]["admin_level"="{lvl}"]{bb};out geom;')
        add_regions(key, _relations_to_polys(data))
    if spec.get("neighbourhoods"):
        log("Borders: neighbourhoods…")
        data = fetch(f'[out:json][timeout:240];(rel["place"~"^(neighbourhood|suburb|quarter)$"]{bb};'
                     f'way["place"~"^(neighbourhood|suburb|quarter)$"]{bb};);out geom;')
        polys = _relations_to_polys(data)
        for el in data.get("elements", []):
            g = el.get("geometry") or []
            if el["type"] == "way" and len(g) >= 4 and g[0] == g[-1]:
                polys.append((f"w{el['id']}", el.get("tags", {}).get("name", "?"), Polygon([(p["lon"], p["lat"]) for p in g])))
        add_regions("neighbourhood", polys)
    for key, layer in spec.get("tiger", {}).items():
        log(f"Borders: {key.replace('_', ' ')} (Census TIGERweb)…")
        try:
            gj = tiger(layer, spec["bbox"])
            raw = []
            for i, f in enumerate(gj.get("features", [])):
                props = f.get("properties") or {}
                g = shape(f["geometry"])
                if not g.is_valid:
                    g = g.buffer(0)
                nm = props.get("NAME") or props.get("BASENAME") or f"{key} {i + 1}"
                raw.append((f"{key}_{i}", nm, g))
            add_regions(key, raw)
        except Exception as ex:  # noqa: BLE001
            log(f"  ! {key} failed: {ex}")

    snap = {
        "id": spec["id"], "name": spec["name"], "description": spec.get("description", ""),
        "center": [round((w + e) / 2, 6), round((s + n) / 2, 6)],
        "boundary": mapping(bnd), "land": None, "water": water, "coastline": coast,
        "lines": transit["lines"], "line_geometry": transit["line_geometry"], "stations": transit["stations"],
        "pois": pois, "admin": admin, "admin_meta": meta,
        "meta": {"source": "GTFS (VTA, Caltrain, BART), OpenStreetMap contributors (ODbL), US Census TIGERweb",
                 "frozen_at": dt.date.today().isoformat(), "real": True,
                 "has_schedules": bool(spec.get("feeds"))},
    }
    if write:
        out = write_map(spec["id"], snap)
        log(f"Wrote {out.name}: {len(snap['stations'])} stations, {len(snap['lines'])} lines, {len(admin)} boundary sets")
    if spec.get("elevation"):
        # Elevation is optional: a failure here leaves a playable map without the sea-level question.
        from .elevation import build_grid, terrain_fetcher
        try:
            grid = build_grid(spec["bbox"], terrain or terrain_fetcher(), zoom=12, step_m=60, log=log)
            if write:
                grid.save(MAPS_DIR / f"{spec['id']}.elev.npz")
                from . import geo
                geo._ELEV.pop(spec["id"], None)
            st = grid.stats()
            log(f"Elevation grid {st['size'][0]}x{st['size'][1]}, {st['min_m']:.0f} to {st['max_m']:.0f} m")
        except Exception as ex:  # noqa: BLE001
            log(f"  ! elevation skipped: {ex}")
    return snap


def _relations_to_polys(data: dict) -> list:
    out = []
    for el in data.get("elements", []):
        if el["type"] != "relation":
            continue
        segs = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]]) for m in el.get("members", [])
                if m.get("type") == "way" and m.get("geometry") and m.get("role") in ("outer", "")]
        polys = list(polygonize(unary_union(segs))) if segs else []
        if polys:
            out.append((f"r{el['id']}", el.get("tags", {}).get("name", f"area {el['id']}"), unary_union(polys)))
    return out


if __name__ == "__main__":
    build(PRESETS[sys.argv[1] if len(sys.argv) > 1 else "silicon_valley"])
