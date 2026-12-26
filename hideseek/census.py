"""US Census TIGERweb client: boundaries, water, colleges, all public domain.

TIGERweb is the Census Bureau's ArcGIS REST service. Every query here asks for GeoJSON in lon/lat,
pages through results, and lets the server simplify shapes to ~5 m so a metro area stays small.
"""
from __future__ import annotations

from typing import Callable

import httpx

BASE = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb"

# (service, layer id) in the *current* vintage. Checked against the service directory, Dec 2026.
LAYERS = {
    "county":            ("tigerWMS_Current", 82),
    "city":              ("tigerWMS_Current", 28),   # incorporated places
    "cdp":               ("tigerWMS_Current", 30),   # census designated places (unincorporated communities)
    "zip":               ("tigerWMS_Current", 2),    # 2020 ZIP Code Tabulation Areas
    "tract":             ("tigerWMS_Current", 8),
    "school_unified":    ("tigerWMS_Current", 14),
    "school_secondary":  ("tigerWMS_Current", 16),
    "school_elementary": ("tigerWMS_Current", 18),
    "congressional":     ("tigerWMS_Current", 54),   # 120th Congress
    "state_senate":      ("tigerWMS_Current", 56),   # 2026 upper
    "state_assembly":    ("tigerWMS_Current", 58),   # 2026 lower
    "urban_area":        ("tigerWMS_Current", 88),
    "water_area":        ("Hydro", 1),               # lakes, reservoirs, bays, ponds
    "water_line":        ("Hydro", 0),               # rivers, creeks, canals
    "college":           ("Special_Land_Use_Areas", 2),
    "nps":               ("Special_Land_Use_Areas", 0),
    "military":          ("Special_Land_Use_Areas", 3),
}

Get = Callable[[str, dict], dict]


def http_get(url: str, params: dict) -> dict:
    r = httpx.get(url, params=params, timeout=180, headers={"User-Agent": "hide-seek-playtest/0.6"})
    r.raise_for_status()
    j = r.json()
    if "error" in j:
        raise RuntimeError(f"TIGERweb: {j['error'].get('message')}")
    return j


def query(kind: str, bbox: list[float] | None = None, where: str = "1=1", fields: str = "*",
          simplify_deg: float = 0.00005, get: Get = http_get, page: int = 1000) -> list[dict]:
    """GeoJSON features of one layer intersecting bbox (south, west, north, east)."""
    service, layer = LAYERS[kind]
    params = {"where": where, "outFields": fields, "returnGeometry": "true", "outSR": "4326", "f": "geojson",
              "resultRecordCount": page}
    if simplify_deg:
        params["maxAllowableOffset"] = simplify_deg
    if bbox:
        s, w, n, e = bbox
        params.update(geometry=f"{w},{s},{e},{n}", geometryType="esriGeometryEnvelope", inSR="4326",
                      spatialRel="esriSpatialRelIntersects")
    out, offset = [], 0
    while True:
        j = get(f"{BASE}/{service}/MapServer/{layer}/query", params | {"resultOffset": offset})
        feats = j.get("features", [])
        out += feats
        more = j.get("exceededTransferLimit") or (j.get("properties") or {}).get("exceededTransferLimit")
        if not feats or not more:
            return out
        offset += len(feats)
