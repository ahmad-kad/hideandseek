"""Map endpoints: anyone may read a map; only the host computer may rebuild or change one."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import threading
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from shapely.geometry import mapping, shape

from . import geo, gtfs, weather
from .access import HOST_ONLY
from .config import ATP_ZIP
from .osm_build import PRESETS, build as osm_build, overpass_fetch
from .packed import map_json
from .poi import catalog, pipeline, sources, store as layer_store

DEFAULT_REACH_M = 402.336      # ¼ mi, the zone a layer's usefulness is rated for
MAX_DEPARTURES = 200

router = APIRouter(prefix="/api")
build_jobs: dict[str, dict] = {}
layer_jobs: dict[str, dict] = {}
_elevation_png: dict[str, bytes] = {}
_transit_dbs: dict = {}
_atp_indexes: dict[str, dict] = {}


def load_map(map_id: str) -> geo.Snapshot:
    try:
        return geo.load_map(map_id)
    except KeyError:
        raise HTTPException(404, "No such map")


def require_map(map_id: str) -> None:
    if not geo.map_exists(map_id):
        raise HTTPException(404, "No such map")


def start_job(jobs: dict, key: str, work, extra: dict | None = None) -> dict:
    """Run `work(status)` once in the background. A second caller while it runs gets the same status."""
    current = jobs.get(key)
    if current and current["state"] == "running":
        return current
    status = jobs[key] = {"state": "running", "log": [], **(extra or {})}

    def job():
        try:
            work(status)
            status["state"] = "done"
        except Exception as e:  # noqa: BLE001 - shown to the host in the job status
            status.update(state="error", error=str(e))

    threading.Thread(target=job, daemon=True).start()
    return status


# ---------------------------------------------------------------- maps
@router.get("/maps")
def list_maps():
    built = [{**m, "built": True} for m in geo.list_maps()]
    have = {m["id"] for m in built}
    return built + [{"id": pid, "name": spec["name"], "description": spec["description"], "stations": None,
                     "built": False, "status": build_jobs.get(pid)}
                    for pid, spec in PRESETS.items() if pid not in have]


@router.post("/maps/build/{preset}", dependencies=HOST_ONLY)
def build_map(preset: str):
    if preset not in PRESETS:
        raise HTTPException(404, "Unknown map preset")

    def work(status):
        osm_build(PRESETS[preset], log=status["log"].append)
        geo.reload_map(preset)
        _elevation_png.pop(preset, None)

    return start_job(build_jobs, preset, work)


@router.get("/maps/build/{preset}")
def build_status(preset: str):
    return build_jobs.get(preset) or {"state": "idle"}


@router.get("/maps/{map_id}")
def get_map(map_id: str, request: Request, modes: str | None = None):
    snap = load_map(map_id)
    want = frozenset(m.strip() for m in modes.split(",") if m.strip()) if modes else None
    return map_json(request, snap, ("payload", want), lambda: snap.client_payload(want))


@router.get("/maps/{map_id}/admin/{key}")
def get_boundaries(map_id: str, key: str, request: Request):
    """One boundary set, simplified for the map. The full polygons stay on the server."""
    snap = load_map(map_id)
    if key not in snap.admin:
        raise HTTPException(404, "No such boundary set")
    return map_json(request, snap, ("admin", key), lambda: {"key": key, "regions": snap.admin_display(key)})


class BoundaryBody(BaseModel):
    key: str
    label: str
    geojson: dict
    name_field: str = "name"


@router.post("/maps/{map_id}/boundaries", dependencies=HOST_ONLY)
def add_boundaries(map_id: str, body: BoundaryBody):
    """Add a boundary set (e.g. city council districts) from a GeoJSON FeatureCollection of polygons."""
    snap = load_map(map_id)
    key = "".join(ch for ch in body.key.lower() if ch.isalnum() or ch == "_")[:32] or "custom"
    boundary = snap.proj.to_ll(snap.boundary)
    regions = []
    for i, feat in enumerate(body.geojson.get("features", [])):
        try:
            geom = shape(feat["geometry"])
            geom = (geom if geom.is_valid else geom.buffer(0)).intersection(boundary)
            if geom.geom_type == "MultiPolygon":
                geom = max(geom.geoms, key=lambda p: p.area)
            props = feat.get("properties") or {}
        except Exception:  # noqa: BLE001 - skip a broken feature, keep the rest
            continue
        if geom.is_empty or geom.geom_type != "Polygon":
            continue
        name = props.get(body.name_field) or props.get("NAME") or props.get("name") or f"{body.label} {i + 1}"
        regions.append({"id": f"{key}{i}", "name": str(name), "polygon": mapping(geom)})
    if len(regions) < 2:
        raise HTTPException(400, "Need at least two polygons inside the map")
    raw = geo.read_map(map_id)
    raw.setdefault("admin", {})[key] = regions
    raw.setdefault("admin_meta", {})[key] = {"label": body.label[:40], "source": "uploaded", "color": "#3d5a80"}
    geo.persist_map(map_id, raw)
    return {"key": key, "regions": len(regions)}


@router.get("/maps/{map_id}/places")
def get_places(map_id: str, request: Request):
    """Place points only, so a new card layer does not re-send the whole map."""
    snap = load_map(map_id)
    return map_json(request, snap, ("places",), lambda: {"pois": snap.raw.get("pois", {}), "poi_meta": snap.poi_meta})


# ---------------------------------------------------------------- map overlays
def _elevation(map_id: str) -> geo.ElevationGrid:
    require_map(map_id)
    grid = geo.elevation_for(map_id)
    if grid is None:
        raise HTTPException(404, "This map has no elevation data")
    return grid


@router.get("/maps/{map_id}/elevation.png")
def elevation_png(map_id: str):
    """Colour-banded elevation with hillshade, for the map overlay (bounds are in the map payload)."""
    grid = _elevation(map_id)
    if map_id not in _elevation_png:
        _elevation_png[map_id] = grid.png()
    return Response(_elevation_png[map_id], media_type="image/png", headers={"Cache-Control": "max-age=3600"})


@router.get("/maps/{map_id}/elevation")
def elevation_at(map_id: str, lon: float, lat: float):
    return {"m": round(_elevation(map_id).at(lon, lat), 1)}


@router.get("/maps/{map_id}/weather")
async def get_weather(map_id: str):
    """The live weather grid the next weather question would freeze, for the gradient layer."""
    snap = load_map(map_id)
    try:
        grid = await asyncio.to_thread(weather.CACHE.grid, snap.id, snap.weather_bounds())
    except weather.WeatherError as e:
        raise HTTPException(503, str(e)) from e
    return {**grid, "metrics": {k: {"label": m["label"], "more": m["more"][1], "less": m["less"][1]}
                                for k, m in weather.METRICS.items() if k in grid["values"]}}


@router.get("/maps/{map_id}/density")
def get_density(map_id: str):
    """Per-tract population density (people/km²) for the density choropleth layer."""
    require_map(map_id)
    density = geo.population_for(map_id)
    if not density:
        raise HTTPException(404, "This map has no population density data")
    return density


# ---------------------------------------------------------------- timetables
def _transit_db(map_id: str):
    path = geo.MAPS_DIR / f"{map_id}.gtfs.sqlite"
    gtfs.unpack(path)
    key = (map_id, path.stat().st_mtime if path.exists() else None)
    if key not in _transit_dbs:
        _transit_dbs[key] = gtfs.open_db(path)
    return _transit_dbs[key]


def _timetable(map_id: str):
    require_map(map_id)
    db = _transit_db(map_id)
    if db is None:
        raise HTTPException(404, "This map has no timetables")
    return db


@router.get("/maps/{map_id}/transit")
def get_transit(map_id: str):
    snap = load_map(map_id)
    db = _transit_db(map_id)
    if db is None:
        return {"available": False}
    return {**gtfs.summary(db), "available": True,
            "stations": [{"id": st["id"], "name": st["name"], "modes": st.get("modes", []), "lines": st.get("lines", [])}
                         for st in snap.raw["stations"]]}


@router.get("/maps/{map_id}/departures")
def get_departures(map_id: str, station: str, date: dt.date | None = None, at: dt.time | None = None, limit: int = 40):
    at = at or dt.datetime.now().time()
    return gtfs.departures(_timetable(map_id), station, date or dt.date.today(), at.hour * 60 + at.minute,
                           min(limit, MAX_DEPARTURES))


@router.get("/maps/{map_id}/routes/{route_id}")
def get_route(map_id: str, route_id: str, date: dt.date | None = None):
    return gtfs.route_table(_timetable(map_id), route_id, date or dt.date.today())


# ---------------------------------------------------------------- card maker: place layers
class LayerBody(BaseModel):
    spec: dict
    sources: list[str]
    file_text: str | None = None          # GeoJSON or CSV for the "file" and "imls" sources
    file_name: str | None = None
    name_field: str | None = None
    atp_path: str | None = None           # output.zip or one spider .geojson; defaults to HIDESEEK_ATP_ZIP


class LayerPatch(BaseModel):
    questions: dict | None = None
    label: str | None = None
    singular: str | None = None
    plural: str | None = None


def _atp_index(path: str) -> dict | None:
    if not path.endswith(".zip"):
        return None
    if path not in _atp_indexes:
        cache = Path(path + ".index.json")
        if not cache.exists():
            with zipfile.ZipFile(path) as z:
                cache.write_text(json.dumps(sources.atp_index(z)))
        _atp_indexes[path] = json.loads(cache.read_text())
    return _atp_indexes[path]


def _fetchers(body: LayerBody) -> dict:
    """source name -> fetch(spec, bbox), checked before the background job starts."""
    atp = body.atp_path or ATP_ZIP
    known = {
        "osm": lambda spec, bbox: sources.fetch_osm(spec, bbox, overpass_fetch),
        "overture": lambda spec, bbox: sources.fetch_overture(spec, bbox),
        "census": lambda spec, bbox: sources.fetch_census(spec, bbox),
        "atp": lambda spec, bbox: sources.fetch_atp(spec, bbox, Path(atp), _atp_index(atp)),
        "imls": lambda spec, bbox: sources.fetch_imls(bbox, body.file_text),
        "file": lambda spec, bbox: sources.fetch_file(bbox, body.file_text, body.file_name, body.name_field),
    }
    missing = {
        "atp": not atp or not Path(atp).exists(),
        "imls": not body.file_text,
        "file": not body.file_text or not body.file_name,
    }
    needs = {
        "atp": "All the Places needs a downloaded weekly run: set HIDESEEK_ATP_ZIP to its output.zip",
        "imls": "Attach the IMLS public library outlet CSV",
        "file": "Attach a GeoJSON or CSV file",
    }
    for name in body.sources:
        if name not in known:
            raise HTTPException(400, f"Unknown source {name}")
        if missing.get(name):
            raise HTTPException(400, needs[name])
    return {name: known[name] for name in body.sources}


def _layer_summary(layer: dict) -> dict:
    return {k: v for k, v in layer.items() if k != "features"} | {"count": len(layer["features"])}


@router.get("/places/brands")
def list_brands(q: str = ""):
    return {"source": catalog.brands().get("source"),
            "brands": catalog.search_brands(q) if q.strip() else catalog.popular()}


@router.get("/places/categories")
def list_categories():
    return [{"key": k, "label": v["label"], "area": v.get("area", False), "imls": v.get("imls", False),
             "census": bool(v.get("census")), "reach_m": v.get("reach")} for k, v in catalog.CATEGORIES.items()]


@router.get("/maps/{map_id}/layers")
def list_layers(map_id: str):
    snap = load_map(map_id)
    layers = layer_store.load_overlay(map_id)["layers"]
    return {"layers": [_layer_summary(l) for l in layers.values()],
            "builtin": {k: len(v) for k, v in snap.pois.items() if k not in layers},
            "atp_available": bool(ATP_ZIP and Path(ATP_ZIP).exists())}


@router.post("/maps/{map_id}/layers", dependencies=HOST_ONLY)
def add_layer(map_id: str, body: LayerBody):
    """Start fetching a place layer (runs in the background; poll the job)."""
    require_map(map_id)
    spec = body.spec
    if spec.get("type") == "category" and spec.get("preset") not in catalog.CATEGORIES:
        raise HTTPException(400, "Unknown category")
    if spec.get("type") == "brand" and not spec.get("wikidata"):
        raise HTTPException(400, "A brand needs its Wikidata id")
    fetchers = _fetchers(body)
    job_id = f"{map_id}:{catalog.layer_key(spec)}"

    def work(status):
        layer = pipeline.build_layer(load_map(map_id), spec, fetchers, log=status["log"].append)
        layer_store.save_layer(map_id, layer)
        status["key"] = layer["key"]

    return start_job(layer_jobs, job_id, work, {"id": job_id})


@router.get("/maps/{map_id}/layers/jobs/{job_key}")
def layer_job_status(map_id: str, job_key: str):
    return layer_jobs.get(f"{map_id}:{job_key}") or {"state": "idle"}


@router.patch("/maps/{map_id}/layers/{key}", dependencies=HOST_ONLY)
def update_layer(map_id: str, key: str, body: LayerPatch):
    changes = body.model_dump(exclude_none=True)
    try:
        layer = layer_store.update_layer(map_id, key, changes)
        if "questions" in changes:       # a new tentacles reach changes how useful it is
            quality = pipeline.rate_layer(load_map(map_id), layer, DEFAULT_REACH_M)
            layer = layer_store.update_layer(map_id, key, {"quality": quality})
    except KeyError:
        raise HTTPException(404, "No such layer")
    return _layer_summary(layer)


@router.delete("/maps/{map_id}/layers/{key}", dependencies=HOST_ONLY)
def delete_layer(map_id: str, key: str):
    if not layer_store.delete_layer(map_id, key):
        raise HTTPException(404, "No such layer")
    return {"ok": True}
