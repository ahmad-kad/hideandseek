"""Game service: FastAPI REST + WebSocket, lobbies, virtual clock, bots, persistence.

Run:  uvicorn hideseek.server:app --reload   (or: python -m hideseek)
"""
from __future__ import annotations

import asyncio
import datetime as dt
import gzip
import hashlib
import json as _json
import logging
import os
import secrets
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import geo
from . import gtfs as gtfs_mod
from . import weather
from .engine import GameError
from .hub import Hub
from .webpush import PushError
from .geo import list_maps, load_map
from .osm_build import PRESETS, build as osm_build, overpass_fetch
from .store import Store

log = logging.getLogger("hideseek")
ROOT = Path(__file__).resolve().parent.parent
DB_PATH = os.environ.get("HIDESEEK_DB", str(ROOT / "hideseek.db"))
WEB_DIST = ROOT / "web" / "dist"
ADVISE_MAX_ROWS = 300    # more than any catalog holds
# Map rebuilds and layer edits stay on the computer running the game. Guests reach it from
# another address, so they can play without being able to rewrite the frozen maps.
_HOSTS = {"127.0.0.1", "::1", "testclient"}
_HITS: dict[tuple[str, str], list[float]] = {}
_HITS_LOCK = threading.Lock()

store = Store(DB_PATH)
hub = Hub(store)


def _warm_maps():
    """Precompute question lookups for every map a lobby uses, off the request path."""
    geo.list_maps()  # the map picker's first listing otherwise parses every snapshot file
    maps = {l.game.settings["map_id"] for l in hub.lobbies.values()} or {"san_jose"}
    for map_id in sorted(maps):
        try:
            geo.load_map(map_id).warm(log.info)
        except Exception:  # noqa: BLE001 - a missing or broken map must not stop the server
            log.exception("warming %s failed", map_id)


def _prime_lobbies():
    """Carve every running round's maps before the server takes requests, so the first view of
    each game after a restart doesn't pay for re-carving the whole round. No request can race
    this: uvicorn only listens once startup is done."""
    t0 = time.monotonic()
    for lobby in hub.lobbies.values():
        g, r = lobby.game, lobby.game.round
        if g.phase != "playing" or r is None:
            continue
        try:
            for key in r.carves:
                g.region(r, key)
        except Exception:  # noqa: BLE001 - a broken game must not stop the server
            log.exception("priming %s failed", g.id)
    log.info("primed running games in %.1f s", time.monotonic() - t0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    hub.restore()
    _prime_lobbies()
    asyncio.get_running_loop().run_in_executor(None, _warm_maps)
    task = asyncio.create_task(hub.loop())
    yield
    task.cancel()
    store.save_clocks([(l.game.id, l.clock.now(), l.clock.speed) for l in hub.lobbies.values()])


app = FastAPI(title="Hide X Hunt", lifespan=lifespan)
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
app.add_middleware(GZipMiddleware, minimum_size=2000)   # real maps are ~4 MB of JSON, ~1 MB zipped


class CreateBody(BaseModel):
    name: str = "Hide X Hunt"
    host_name: str
    sandbox: bool = False


class JoinBody(BaseModel):
    name: str


class PreviewBody(BaseModel):
    token: str
    view_as: str | None = None
    qid: str
    pos: list[float]
    extra: dict = {}


class SpeedBody(BaseModel):
    token: str
    speed: float | None = None
    jump_minutes: float | None = None


BUILD_STATUS: dict[str, dict] = {}
PACKED_GZIP_LEVEL = 6   # zlib's default: within a few % of level 9's size, several times faster to build


def _pack(value) -> tuple[bytes, bytes, str]:
    raw = _json.dumps(value, separators=(",", ":")).encode()
    return raw, gzip.compress(raw, PACKED_GZIP_LEVEL), '"%s"' % hashlib.blake2b(raw, digest_size=12).hexdigest()


def _packed_response(request: Request, packed: tuple[bytes, bytes, str]) -> Response:
    raw, zipped, etag = packed
    headers = {"ETag": etag, "Vary": "Accept-Encoding", "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(zipped, media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
    return Response(raw, media_type="application/json", headers=headers)


def packed_json(request: Request, snap, key: tuple, build) -> Response:
    """Static map data as JSON encoded and gzipped once per map snapshot, with an ETag.

    FastAPI would otherwise re-walk every coordinate through jsonable_encoder and the gzip
    middleware would recompress hundreds of KB on every request. The bytes live on the snapshot,
    so a reloaded map (new place layers) gets fresh ones automatically."""
    cache = snap.__dict__.setdefault("_packed", {})
    hit = cache.get(key)
    if hit is None:
        hit = cache[key] = _pack(build())
    return _packed_response(request, hit)


_RESULTS: dict[int, tuple] = {}
_RESULTS_LOCK = threading.Lock()
RESULTS_CACHE_SIZE = 256


def result_json(request: Request, value: dict) -> Response:
    """A preview or advice result, encoded once. The game caches repeat results as the same
    object, so a repeat request is just bytes (keyed by identity, holding the object)."""
    with _RESULTS_LOCK:
        hit = _RESULTS.get(id(value))
    if hit is None or hit[0] is not value:
        hit = (value, _pack(value))
        with _RESULTS_LOCK:
            _RESULTS[id(value)] = hit
            if len(_RESULTS) > RESULTS_CACHE_SIZE:
                _RESULTS.pop(next(iter(_RESULTS)))
    return _packed_response(request, hit[1])


STARTED = time.time()


def _peer_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _via_tunnel(request: Request) -> bool:
    """cloudflared connects from this computer, so the TCP peer looks local. Cloudflare marks the hop."""
    return bool(request.headers.get("cf-ray") or request.headers.get("cf-connecting-ip"))


def _client_ip(request: Request) -> str:
    """Guest address for rate limits. Trust Cloudflare's client IP only on the local tunnel hop."""
    peer = _peer_ip(request)
    if peer in _HOSTS and _via_tunnel(request):
        forwarded = (request.headers.get("cf-connecting-ip") or "").strip()
        return forwarded or "tunnel"
    return peer


def _listen_port(request: Request) -> int | None:
    server = (getattr(request, "scope", None) or {}).get("server")
    if isinstance(server, (list, tuple)) and len(server) >= 2 and server[1] is not None:
        return int(server[1])
    return None


def _admin_port() -> int | None:
    """Host-only listener used when Docker hides the real caller address."""
    raw = os.environ.get("HIDESEEK_ADMIN_PORT", "").strip()
    if not raw:
        return None
    port = int(raw)
    public = int(os.environ.get("PORT", "8000"))
    if port == public:
        return None
    return port


def require_host(request: Request) -> None:
    """Allow map changes from this computer, or from a caller that knows HIDESEEK_ADMIN."""
    if _peer_ip(request) in _HOSTS and not _via_tunnel(request):
        return
    # Published container ports arrive from Docker's gateway, including the host's own browser.
    # The admin port is published on 127.0.0.1 only, so reaching it means the caller is on this computer.
    if _admin_port() is not None and _listen_port(request) == _admin_port() and not _via_tunnel(request):
        return
    secret = os.environ.get("HIDESEEK_ADMIN", "")
    offered = request.headers.get("x-hideseek-admin", "")
    if secret and offered and len(offered) == len(secret) and secrets.compare_digest(offered, secret):
        return
    raise HTTPException(403, "Only the host computer can change maps")


def _allow(request: Request, action: str, limit: int, window: float) -> None:
    # Docker's published port hides each guest's address, so every caller shares one bucket.
    # The higher ceiling still stops a flood, and leaves room for a full lobby to join.
    if os.environ.get("HIDESEEK_DOCKER") == "1":
        limit = {"create": 40, "join": 80}.get(action, limit)
    now = time.time()
    key = (_client_ip(request), action)
    with _HITS_LOCK:
        hits = [t for t in _HITS.get(key, []) if now - t < window]
        if len(hits) >= limit:
            raise HTTPException(429, "Too many tries. Wait a few minutes.")
        hits.append(now)
        _HITS[key] = hits


@app.get("/api/health")
def api_health():
    """Liveness for monitors and the CI smoke test: counts only, nothing about players."""
    lobbies = list(hub.lobbies.values())
    return {"ok": True, "uptime_s": round(time.time() - STARTED),
            "lobbies": len(lobbies), "playing": sum(1 for l in lobbies if l.game.phase == "playing"),
            "sockets": sum(len(l.sockets) for l in lobbies)}


@app.get("/api/maps")
def api_maps():
    built = list_maps()
    have = {m["id"] for m in built}
    out = [{**m, "built": True} for m in built]
    for pid, spec in PRESETS.items():
        if pid not in have:
            out.append({"id": pid, "name": spec["name"], "description": spec["description"], "stations": None,
                        "built": False, "status": BUILD_STATUS.get(pid)})
    return out


@app.post("/api/maps/build/{preset}")
def api_build_map(preset: str, request: Request):
    require_host(request)
    if preset not in PRESETS:
        raise HTTPException(404, "Unknown map preset")
    st = BUILD_STATUS.get(preset)
    if st and st.get("state") == "running":
        return st
    BUILD_STATUS[preset] = {"state": "running", "log": []}

    def job():
        stt = BUILD_STATUS[preset]
        try:
            osm_build(PRESETS[preset], log=lambda m: stt["log"].append(m))
            geo._CACHE.pop(preset, None)
            stt["state"] = "done"
        except Exception as e:  # noqa: BLE001
            stt["state"] = "error"
            stt["error"] = str(e)

    threading.Thread(target=job, daemon=True).start()
    return BUILD_STATUS[preset]


@app.get("/api/maps/build/{preset}")
def api_build_status(preset: str):
    return BUILD_STATUS.get(preset) or {"state": "idle"}


@app.get("/api/maps/{map_id}")
def api_map(map_id: str, request: Request, modes: str | None = None):
    try:
        snap = load_map(map_id)
    except KeyError:
        raise HTTPException(404, "No such map")
    want = frozenset(m.strip() for m in modes.split(",") if m.strip()) if modes else None
    return packed_json(request, snap, ("payload", want), lambda: snap.client_payload(want))


@app.get("/api/maps/{map_id}/admin/{key}")
def api_admin_layer(map_id: str, key: str, request: Request):
    """One boundary set, simplified for the map. The full polygons stay on the server."""
    try:
        snap = load_map(map_id)
    except KeyError:
        raise HTTPException(404, "No such map")
    if key not in snap.admin:
        raise HTTPException(404, "No such boundary set")
    return packed_json(request, snap, ("admin", key), lambda: {"key": key, "regions": snap.admin_display(key)})


@app.get("/api/maps/{map_id}/places")
def api_map_places(map_id: str, request: Request):
    """Place points only, so a new card layer does not re-send the whole map."""
    try:
        snap = load_map(map_id)
    except KeyError:
        raise HTTPException(404, "No such map")
    return packed_json(request, snap, ("places",), lambda: {"pois": snap.raw.get("pois", {}), "poi_meta": snap.poi_meta})


_ELEV_PNG: dict = {}


@app.get("/api/maps/{map_id}/elevation.png")
def api_elevation_png(map_id: str):
    """Colour-banded elevation with hillshade, for the map overlay (bounds are in the map payload)."""
    grid = geo.elevation_for(map_id)
    if grid is None:
        raise HTTPException(404, "This map has no elevation data")
    if map_id not in _ELEV_PNG:
        _ELEV_PNG[map_id] = grid.png()
    return Response(_ELEV_PNG[map_id], media_type="image/png", headers={"Cache-Control": "max-age=3600"})


@app.get("/api/maps/{map_id}/elevation")
def api_elevation_at(map_id: str, lon: float, lat: float):
    grid = geo.elevation_for(map_id)
    if grid is None:
        raise HTTPException(404, "This map has no elevation data")
    return {"m": round(grid.at(lon, lat), 1)}


@app.get("/api/maps/{map_id}/weather")
async def api_weather(map_id: str):
    """The live weather grid the next weather question would freeze, for the gradient layer."""
    try:
        snap = load_map(map_id)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    try:
        grid = await asyncio.to_thread(weather.CACHE.grid, snap.id, snap.weather_bounds())
    except weather.WeatherError as e:
        raise HTTPException(503, str(e)) from e
    return {**grid, "metrics": {k: {"label": m["label"], "more": m["more"][1], "less": m["less"][1]}
                                for k, m in weather.METRICS.items() if k in grid["values"]}}


@app.get("/api/maps/{map_id}/density")
def api_density(map_id: str):
    """Per-tract population density (people/km²) for the density choropleth layer."""
    pop = geo.population_for(map_id)
    if not pop:
        raise HTTPException(404, "This map has no population density data")
    return pop


_DBS: dict = {}


def _transit_db(map_id: str):
    path = geo.MAPS_DIR / f"{map_id}.gtfs.sqlite"
    key = (map_id, path.stat().st_mtime if path.exists() else None)
    if key not in _DBS:
        _DBS[key] = gtfs_mod.open_db(path)
    return _DBS[key]


def _date(s: str | None) -> dt.date:
    return dt.date.fromisoformat(s) if s else dt.date.today()


@app.get("/api/maps/{map_id}/transit")
def api_transit(map_id: str):
    db = _transit_db(map_id)
    if db is None:
        return {"available": False}
    snap = load_map(map_id)
    out = gtfs_mod.summary(db)
    out["available"] = True
    out["stations"] = [{"id": st["id"], "name": st["name"], "modes": st.get("modes", []), "lines": st.get("lines", [])}
                       for st in snap.raw["stations"]]
    return out


@app.get("/api/maps/{map_id}/departures")
def api_departures(map_id: str, station: str, date: str | None = None, at: str | None = None, limit: int = 40):
    db = _transit_db(map_id)
    if db is None:
        raise HTTPException(404, "This map has no timetables")
    h, m = (at or dt.datetime.now().strftime("%H:%M")).split(":")
    return gtfs_mod.departures(db, station, _date(date), int(h) * 60 + int(m), min(limit, 200))


@app.get("/api/maps/{map_id}/routes/{route_id}")
def api_route(map_id: str, route_id: str, date: str | None = None):
    db = _transit_db(map_id)
    if db is None:
        raise HTTPException(404, "This map has no timetables")
    return gtfs_mod.route_table(db, route_id, _date(date))


class BoundaryBody(BaseModel):
    key: str
    label: str
    geojson: dict
    name_field: str = "name"


@app.post("/api/maps/{map_id}/boundaries")
def api_add_boundaries(map_id: str, body: BoundaryBody, request: Request):
    require_host(request)
    """Add a boundary set (e.g. city council districts) from a GeoJSON FeatureCollection of polygons."""
    from shapely.geometry import mapping as _mapping, shape as _shape
    if not geo.map_exists(map_id):
        raise HTTPException(404, "No such map")
    key = "".join(ch for ch in body.key.lower() if ch.isalnum() or ch == "_")[:32] or "custom"
    raw = geo.read_map(map_id)
    snap = load_map(map_id)
    bnd = snap.proj.to_ll(snap.boundary)
    regs = []
    for i, feat in enumerate(body.geojson.get("features", [])):
        try:
            g = _shape(feat["geometry"])
            if not g.is_valid:
                g = g.buffer(0)
            g = g.intersection(bnd)
            if g.geom_type == "MultiPolygon":
                g = max(g.geoms, key=lambda p: p.area)
            if g.is_empty or g.geom_type != "Polygon":
                continue
            props = feat.get("properties") or {}
            regs.append({"id": f"{key}{i}", "name": str(props.get(body.name_field) or props.get("NAME") or props.get("name") or f"{body.label} {i + 1}"),
                         "polygon": _mapping(g)})
        except Exception:  # noqa: BLE001
            continue
    if len(regs) < 2:
        raise HTTPException(400, "Need at least two polygons inside the map")
    raw.setdefault("admin", {})[key] = regs
    raw.setdefault("admin_meta", {})[key] = {"label": body.label[:40], "source": "uploaded", "color": "#3d5a80"}
    geo.write_map(map_id, raw)
    geo._CACHE.pop(map_id, None)
    return {"key": key, "regions": len(regs)}


# ---------------------------------------------------------------- card maker: place layers
from .poi import catalog as poi_catalog, pipeline as poi_pipeline, sources as poi_sources, store as poi_store  # noqa: E402

LAYER_JOBS: dict[str, dict] = {}
ATP_ZIP = os.environ.get("HIDESEEK_ATP_ZIP")            # path to an All the Places output.zip, if you have one
_ATP_INDEX: dict = {}


class LayerBody(BaseModel):
    spec: dict
    sources: list[str]
    file_text: str | None = None          # GeoJSON or CSV for the "file" and "imls" sources
    file_name: str | None = None
    name_field: str | None = None
    atp_path: str | None = None           # output.zip or one spider .geojson; defaults to HIDESEEK_ATP_ZIP


def _atp_index(path: str) -> dict | None:
    if not path.endswith(".zip"):
        return None
    if path not in _ATP_INDEX:
        cache = Path(path + ".index.json")
        if cache.exists():
            _ATP_INDEX[path] = _json.loads(cache.read_text())
        else:
            import zipfile as _zf
            with _zf.ZipFile(path) as z:
                _ATP_INDEX[path] = poi_sources.atp_index(z)
            cache.write_text(_json.dumps(_ATP_INDEX[path]))
    return _ATP_INDEX[path]


def _fetchers(body: LayerBody) -> dict:
    out = {}
    for name in body.sources:
        if name == "osm":
            out["osm"] = lambda spec, bbox: poi_sources.fetch_osm(spec, bbox, overpass_fetch)
        elif name == "overture":
            out["overture"] = lambda spec, bbox: poi_sources.fetch_overture(spec, bbox)
        elif name == "atp":
            path = body.atp_path or ATP_ZIP
            if not path or not Path(path).exists():
                raise HTTPException(400, "All the Places needs a downloaded weekly run: set HIDESEEK_ATP_ZIP to its output.zip")
            out["atp"] = lambda spec, bbox, path=path: poi_sources.fetch_atp(spec, bbox, Path(path), _atp_index(path))
        elif name == "census":
            out["census"] = lambda spec, bbox: poi_sources.fetch_census(spec, bbox)
        elif name == "imls":
            if not body.file_text:
                raise HTTPException(400, "Attach the IMLS public library outlet CSV")
            out["imls"] = lambda spec, bbox: poi_sources.fetch_imls(bbox, body.file_text)
        elif name == "file":
            if not body.file_text or not body.file_name:
                raise HTTPException(400, "Attach a GeoJSON or CSV file")
            out["file"] = lambda spec, bbox: poi_sources.fetch_file(bbox, body.file_text, body.file_name, body.name_field)
        else:
            raise HTTPException(400, f"Unknown source {name}")
    return out


@app.get("/api/places/brands")
def api_brands(q: str = ""):
    rows = poi_catalog.search_brands(q) if q.strip() else poi_catalog.popular()
    return {"source": poi_catalog.brands().get("source"), "brands": rows}


@app.get("/api/places/categories")
def api_categories():
    return [{"key": k, "label": v["label"], "area": v.get("area", False), "imls": v.get("imls", False),
             "census": bool(v.get("census")),
             "reach_m": v.get("reach")} for k, v in poi_catalog.CATEGORIES.items()]


def _layer_summary(layer: dict) -> dict:
    return {k: v for k, v in layer.items() if k != "features"} | {"count": len(layer["features"])}


@app.get("/api/maps/{map_id}/layers")
def api_layers(map_id: str):
    if not geo.map_exists(map_id):
        raise HTTPException(404, "No such map")
    ov = poi_store.load_overlay(map_id)
    snap = load_map(map_id)
    builtin = {k: len(v) for k, v in snap.pois.items() if k not in ov["layers"]}
    return {"layers": [_layer_summary(l) for l in ov["layers"].values()], "builtin": builtin,
            "atp_available": bool(ATP_ZIP and Path(ATP_ZIP).exists())}


@app.post("/api/maps/{map_id}/layers")
def api_add_layer(map_id: str, body: LayerBody, request: Request):
    require_host(request)
    """Start fetching a place layer (runs in the background; poll the job)."""
    if not geo.map_exists(map_id):
        raise HTTPException(404, "No such map")
    spec = body.spec
    if spec.get("type") == "category" and spec.get("preset") not in poi_catalog.CATEGORIES:
        raise HTTPException(400, "Unknown category")
    if spec.get("type") == "brand" and not spec.get("wikidata"):
        raise HTTPException(400, "A brand needs its Wikidata id")
    fetchers = _fetchers(body)
    job_id = f"{map_id}:{poi_catalog.layer_key(spec)}"
    if LAYER_JOBS.get(job_id, {}).get("state") == "running":
        return LAYER_JOBS[job_id] | {"id": job_id}
    st = LAYER_JOBS[job_id] = {"state": "running", "log": [], "id": job_id}

    def job():
        try:
            layer = poi_pipeline.build_layer(load_map(map_id), spec, fetchers, log=st["log"].append)
            poi_store.save_layer(map_id, layer)
            st.update(state="done", key=layer["key"])
        except Exception as e:  # noqa: BLE001
            st.update(state="error", error=str(e))

    threading.Thread(target=job, daemon=True).start()
    return st


@app.get("/api/maps/{map_id}/layers/jobs/{job_key}")
def api_layer_job(map_id: str, job_key: str):
    return LAYER_JOBS.get(f"{map_id}:{job_key}") or {"state": "idle"}


class LayerPatch(BaseModel):
    questions: dict | None = None
    label: str | None = None
    singular: str | None = None
    plural: str | None = None


@app.patch("/api/maps/{map_id}/layers/{key}")
def api_patch_layer(map_id: str, key: str, body: LayerPatch, request: Request):
    require_host(request)
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        layer = poi_store.update_layer(map_id, key, changes)
    except KeyError:
        raise HTTPException(404, "No such layer")
    if "questions" in changes:       # a new tentacles reach changes how useful it is
        layer["quality"] = poi_pipeline.rate_layer(load_map(map_id), layer, 402.336)
        poi_store.save_layer(map_id, layer)
    return _layer_summary(poi_store.load_overlay(map_id)["layers"][key])


@app.delete("/api/maps/{map_id}/layers/{key}")
def api_delete_layer(map_id: str, key: str, request: Request):
    require_host(request)
    if not poi_store.delete_layer(map_id, key):
        raise HTTPException(404, "No such layer")
    return {"ok": True}


@app.get("/api/lobbies")
def api_lobbies():
    # Names and phases are fine to show. Codes and lobby ids would let a stranger walk into any game.
    return [l.summary(public=True) for l in hub.lobbies.values()]


@app.post("/api/lobbies")
def api_create(body: CreateBody, request: Request):
    _allow(request, "create", 12, 600)
    lobby, pid, token = hub.create(body.name, body.host_name, body.sandbox)
    return {"lobby": lobby.game.id, "code": lobby.game.code, "player": pid, "token": token}


@app.post("/api/lobbies/{key}/join")
def api_join(key: str, body: JoinBody, request: Request):
    _allow(request, "join", 20, 600)
    lobby = hub.find_code(key)
    pid, token = lobby.join(body.name)
    return {"lobby": lobby.game.id, "code": lobby.game.code, "player": pid, "token": token}


@app.post("/api/lobbies/{key}/clock")
async def api_clock(key: str, body: SpeedBody):
    lobby = hub.find(key)
    pid = hub.auth(lobby, body.token)
    if pid != lobby.game.host_id or not lobby.game.sandbox:
        raise HTTPException(403, "Sandbox host only")
    if body.speed is not None:
        if not 0.1 <= body.speed <= 600:
            raise HTTPException(400, "Speed 0.1–600")
        lobby.set_speed(body.speed)
    if body.jump_minutes:
        lobby.clock.jump(60 * body.jump_minutes)
    store.save_clock(lobby.game.id, lobby.clock.now(), lobby.clock.speed)
    await hub.push(lobby, force=True)
    return {"speed": lobby.clock.speed, "now": lobby.clock.now()}


async def _with_weather(lobby, cmd: dict) -> dict:
    """Weather asks carry the live grid into the command log; players can't supply their own."""
    if not isinstance(cmd, dict):
        raise ValueError("command must be an object")
    cmd = {k: v for k, v in cmd.items() if k != "weather"}
    if cmd.get("type") == "ask" and str(cmd.get("qid", "")).startswith("weather."):
        cmd["weather"] = await asyncio.to_thread(lobby.weather_grid)
    return cmd


@app.post("/api/lobbies/{key}/preview")
def api_preview(key: str, body: PreviewBody, request: Request):
    lobby = hub.find(key)
    pid = hub.auth(lobby, body.token)
    g = lobby.game
    if body.view_as and g.sandbox and pid == g.host_id and body.view_as in g.players:
        pid = body.view_as
    try:
        extra = {k: v for k, v in (body.extra or {}).items() if k != "weather"}
        if body.qid.startswith("weather."):
            extra["weather"] = lobby.weather_grid()
        return result_json(request, g.preview(pid, body.qid, body.pos, extra))
    except (GameError, ValueError) as e:
        raise HTTPException(400, str(e))


class AdviseBody(BaseModel):
    token: str
    pos: list[float]
    view_as: str | None = None
    limit: int = 6


@app.post("/api/lobbies/{key}/advise")
def api_advise(key: str, body: AdviseBody, request: Request):
    """Best questions to ask from `pos`, ranked by expected information. Seekers' own map only."""
    lobby = hub.find(key)
    pid = hub.auth(lobby, body.token)
    g = lobby.game
    if body.view_as and g.sandbox and pid == g.host_id and body.view_as in g.players:
        pid = body.view_as
    try:
        # the full ranking (every question) lets the menu mark each tile without one call per tile
        return result_json(request, g.advise(pid, body.pos, limit=max(1, min(body.limit, ADVISE_MAX_ROWS))))
    except (GameError, ValueError) as e:
        raise HTTPException(400, str(e))


class ThermoAimBody(BaseModel):
    token: str
    qid: str
    start: list[float]
    view_as: str | None = None


@app.post("/api/lobbies/{key}/thermo_aims")
def api_thermo_aims(key: str, body: ThermoAimBody, request: Request):
    """Thermometer ends worth travelling to from `start`, each with the split it would give."""
    lobby = hub.find(key)
    pid = hub.auth(lobby, body.token)
    g = lobby.game
    if body.view_as and g.sandbox and pid == g.host_id and body.view_as in g.players:
        pid = body.view_as
    try:
        return result_json(request, g.thermo_aims(pid, body.qid, body.start))
    except (GameError, ValueError) as e:
        raise HTTPException(400, str(e))


class TrailsBody(BaseModel):
    token: str
    view_as: str | None = None


@app.post("/api/lobbies/{key}/trails")
def api_trails(key: str, body: TrailsBody):
    """This round's routes the caller may see, with distance and time. Polled, not pushed:
    a route is too big to resend with every state update."""
    lobby = hub.find(key)
    pid = hub.auth(lobby, body.token)
    g = lobby.game
    if body.view_as and g.sandbox and pid == g.host_id and body.view_as in g.players:
        pid = body.view_as
    with g.lock:
        return g.trails_for(pid, lobby.clock.now())


class PushBody(BaseModel):
    token: str
    endpoint: str
    p256dh: str = ""
    auth: str = ""


@app.get("/api/push/key")
def api_push_key():
    """The server's public VAPID key, which a browser needs to subscribe."""
    return {"key": hub.pusher.vapid.public_key}


@app.post("/api/lobbies/{key}/push")
def api_push_subscribe(key: str, body: PushBody):
    lobby = hub.find(key)
    pid = hub.auth(lobby, body.token)
    try:
        hub.pusher.subscribe(lobby.game.id, pid, body.endpoint, body.p256dh, body.auth)
    except (PushError, ValueError) as e:
        raise HTTPException(400, str(e))
    hub.pusher.mark(lobby.game)
    return {"ok": True}


@app.post("/api/lobbies/{key}/push/remove")
def api_push_unsubscribe(key: str, body: PushBody):
    lobby = hub.find(key)
    hub.auth(lobby, body.token)
    hub.pusher.unsubscribe(lobby.game.id, body.endpoint)
    return {"ok": True}


@app.get("/api/lobbies/{key}/export")
def api_export(key: str, token: str = ""):
    lobby = hub.find(key)
    pid = hub.auth(lobby, token)
    if pid != lobby.game.host_id:
        raise HTTPException(403, "Only the lobby host can export the command log")
    return JSONResponse({"lobby": lobby.summary(), "seed": lobby.game.seed,
                         "commands": [{"seq": s, "t": t, "pid": p, "cmd": c if c.get("type") != "_join" else {**c, "token": "…"}}
                                      for s, t, p, c in store.commands(lobby.game.id)]})


@app.websocket("/ws/{key}")
async def ws_endpoint(ws: WebSocket, key: str):
    """The player token arrives in the first message, so it stays out of the URL and the access log."""
    lobby = hub.find(key)
    await ws.accept()
    try:
        hello = await asyncio.wait_for(ws.receive_json(), timeout=5)
    except (TimeoutError, WebSocketDisconnect, ValueError, TypeError):
        await ws.close(code=4403)
        return
    if not isinstance(hello, dict) or hello.get("type") != "auth":
        await ws.close(code=4403)
        return
    try:
        pid = hub.auth(lobby, str(hello.get("token") or ""))
    except HTTPException:
        await ws.close(code=4403)
        return
    g = lobby.game
    sandbox_host = g.sandbox and pid == g.host_id
    view_as = hello.get("view_as")
    acting = view_as if (sandbox_host and view_as in g.players) else pid
    lobby.sockets[ws] = {"pid": pid, "view_as": acting, "god": bool(hello.get("god")) and sandbox_host,
                         "visible": bool(hello.get("visible", True)), "version": None}
    await hub.push(lobby, force=True)
    try:
        while True:
            msg = await ws.receive_json()
            if msg.get("type") == "cmd":
                try:
                    cmd = await _with_weather(lobby, msg["cmd"])
                    lobby.execute(lobby.sockets[ws]["view_as"], cmd)
                    await ws.send_json({"type": "ok", "id": msg.get("id")})
                except GameError as e:
                    await ws.send_json({"type": "error", "id": msg.get("id"), "message": str(e)})
                except (KeyError, ValueError, TypeError) as e:
                    await ws.send_json({"type": "error", "id": msg.get("id"), "message": f"Bad command: {e}"})
                await hub.push(lobby)
            elif msg.get("type") == "visibility":
                lobby.sockets[ws]["visible"] = bool(msg.get("visible"))
            elif msg.get("type") == "view_as" and sandbox_host:
                target = msg.get("pid")
                if target in g.players:
                    lobby.sockets[ws]["view_as"] = target
                lobby.sockets[ws]["god"] = bool(msg.get("god"))
                await hub.push(lobby, force=True)
    except WebSocketDisconnect:
        pass
    finally:
        lobby.sockets.pop(ws, None)


class _HashedAssets(StaticFiles):
    """Vite names every asset by its content hash, so a cached copy can never be stale."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


if WEB_DIST.exists():
    app.mount("/assets", _HashedAssets(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        root = WEB_DIST.resolve()
        if path:
            candidate = (WEB_DIST / path).resolve()
            if candidate.is_file() and candidate.is_relative_to(root):
                # the service worker and manifest have fixed names, so they must be revalidated
                fixed_name = path in ("sw.js", "manifest.webmanifest")
                return FileResponse(candidate, headers={"Cache-Control": "no-cache"} if fixed_name else None)
        # The HTML names hashed assets, so a cached copy keeps serving a stale UI.
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
