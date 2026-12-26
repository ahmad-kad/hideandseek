"""Population density per census tract, for the density measuring question.

Baked once next to the snapshot as maps/<id>.pop.json: {tract id in the snapshot: people per km²}.
Census 2020 counts (POP100) and land area come from TIGERweb's Census 2020 tract layer; a tract
matches the snapshot by name, and by its internal point when several counties share a name.

    python -m hideseek.population san_jose
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Callable

from shapely.geometry import Point, shape

log = logging.getLogger("hideseek.population")

TRACTS_2020_URL = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/tigerWMS_Census2020/MapServer/6/query"
FIELDS = "GEOID,NAME,POP100,AREALAND,INTPTLAT,INTPTLON"
PAGE = 1000
M2_PER_KM2 = 1e6


class PopulationError(Exception):
    """Raised when tract populations can't be fetched or matched."""


def _http_get(url: str, params: dict) -> dict:
    import httpx

    r = httpx.get(url, params=params, timeout=120, headers={"User-Agent": "hide-seek-playtest/0.6"})
    r.raise_for_status()
    return r.json()


def fetch_tracts(bbox: tuple[float, float, float, float], get: Callable = _http_get) -> list[dict]:
    """Census 2020 tract attributes intersecting bbox (west, south, east, north)."""
    w, s, e, n = bbox
    out, offset = [], 0
    while True:
        j = get(TRACTS_2020_URL, {"where": "1=1", "outFields": FIELDS, "returnGeometry": "false", "f": "json",
                                  "geometry": f"{w},{s},{e},{n}", "geometryType": "esriGeometryEnvelope",
                                  "inSR": "4326", "spatialRel": "esriSpatialRelIntersects",
                                  "resultOffset": offset, "resultRecordCount": PAGE})
        if "error" in j:
            raise PopulationError(f"TIGERweb: {j['error'].get('message')}")
        rows = [f["attributes"] for f in j.get("features", [])]
        out += rows
        if len(rows) < PAGE:
            return out
        offset += PAGE


def densities(tracts: list[dict], census: list[dict]) -> dict[str, float]:
    """Snapshot tract id -> people per km² of land. `tracts` are the snapshot's {"id", "name", "polygon"}."""
    by_name: dict[str, list[dict]] = {}
    for c in census:
        by_name.setdefault(c["NAME"], []).append(c)
    out = {}
    for t in tracts:
        cands = by_name.get(t["name"], [])
        if len(cands) > 1:
            poly = shape(t["polygon"])
            cands = [c for c in cands if poly.buffer(0.002).covers(Point(float(c["INTPTLON"]), float(c["INTPTLAT"])))]
        if len(cands) != 1:
            log.warning("no single census match for %s (%d candidates)", t["name"], len(cands))
            continue
        c = cands[0]
        land = float(c["AREALAND"] or 0) / M2_PER_KM2
        out[t["id"]] = round(float(c["POP100"] or 0) / land, 1) if land > 0 else 0.0
    return out


def bake(map_id: str, get: Callable = _http_get) -> Path:
    from .geo import MAPS_DIR, load_map

    snap = load_map(map_id)
    tracts = snap.raw.get("admin", {}).get("tract")
    if not tracts:
        raise PopulationError(f"{map_id} has no census tracts")
    dens = densities(tracts, fetch_tracts(snap.weather_bounds(), get))
    path = MAPS_DIR / f"{map_id}.pop.json"
    path.write_text(json.dumps(dens, sort_keys=True))
    log.info("baked %d of %d tracts to %s", len(dens), len(tracts), path)
    return path


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(bake(sys.argv[1] if len(sys.argv) > 1 else "san_jose"))
