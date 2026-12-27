"""Game service: lobbies over REST and WebSocket, plus the built web app. Maps live in `map_api`.

Run:  python -m hideseek   (or, reloading on edits: uvicorn hideseek.server:app --reload)
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import geo, hosting, map_api
from .access import HOST_ONLY, Guard, is_host, rate_limit
from .config import DB_PATH, WEB_DIST
from .engine import GameError
from .game_configs import CONFIGS
from .hub import Hub, Lobby
from .live import Seat
from .packed import asset_file, result_json
from .store import Store

log = logging.getLogger("hideseek")
ADVISE_MAX_ROWS = 300       # more than any catalog holds
AUTH_TIMEOUT_S = 5
WS_REFUSED = 4403
WS_TOO_SLOW = 4408
NO_CACHE = {"Cache-Control": "no-cache"}
STARTED = time.time()

store = Store(DB_PATH)
hub = Hub(store)


def _warm_maps():
    """Precompute question lookups for every map a lobby uses, off the request path."""
    geo.list_maps()  # the map picker's first listing otherwise parses every snapshot file
    for map_id in sorted({l.game.settings["map_id"] for l in hub.lobbies.values()} or {"san_jose"}):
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
    hosting.stop_sharing()
    store.save_clocks([(l.game.id, l.clock.now(), l.clock.speed) for l in hub.lobbies.values()])


app = FastAPI(title="Hide X Hunt", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=2000)   # real maps are ~4 MB of JSON, ~1 MB zipped
app.add_middleware(Guard)
app.include_router(map_api.router)


@app.exception_handler(GameError)
async def game_error(_request: Request, exc: GameError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.get("/api/health")
def api_health():
    """Liveness for monitors and the CI smoke test: counts only, nothing about players."""
    lobbies = list(hub.lobbies.values())
    return {"ok": True, "uptime_s": round(time.time() - STARTED),
            "lobbies": len(lobbies), "playing": sum(1 for l in lobbies if l.game.phase == "playing"),
            "sockets": sum(len(l.sockets) for l in lobbies)}


# ---------------------------------------------------------------- opening and joining a lobby
class CreateBody(BaseModel):
    host_name: str = Field(max_length=80)
    name: str = Field("Hide X Hunt", max_length=80)
    sandbox: bool = False
    config: str | None = None       # a ready-made game, see game_configs
    guided: bool = False            # a practice game already under way, for someone's first try


class JoinBody(BaseModel):
    name: str = Field(max_length=80)


@app.get("/api/configs")
def api_configs():
    """Ready-made games the home page can open in one tap."""
    return [{"id": k, "name": c["name"], "description": c["description"]} for k, c in CONFIGS.items()]


@app.get("/api/invite-links")
def api_invite_links(request: Request):
    """Addresses to put in an invite, best first. Only the host computer is told its private ones."""
    return hosting.invite_links(is_host(request))


@app.get("/api/share", dependencies=HOST_ONLY)
def api_share_status():
    return hosting.share_status()


@app.post("/api/share", dependencies=HOST_ONLY)
def api_share():
    """Open an https link anyone can use. Fetches Cloudflare's tunnel program the first time."""
    hosting.start_sharing()
    return hosting.share_status()


@app.delete("/api/share", dependencies=HOST_ONLY)
def api_stop_sharing():
    hosting.stop_sharing()
    return hosting.share_status()


@app.get("/api/lobbies")
def api_lobbies():
    # Names and phases are fine to show. Codes and lobby ids would let a stranger walk into any game.
    return [l.summary(public=True) for l in hub.lobbies.values()]


@app.post("/api/lobbies", dependencies=[rate_limit("create", 12, docker_limit=40)])
def api_create(body: CreateBody):
    if body.config is not None and body.config not in CONFIGS:
        raise HTTPException(404, "No such game config")
    if body.guided:
        lobby, pid, token = hub.create("First practice", body.host_name, True, "practice")
        lobby.start_guided()
    else:
        lobby, pid, token = hub.create(body.name, body.host_name, body.sandbox, body.config)
    return {"lobby": lobby.game.id, "code": lobby.game.code, "player": pid, "token": token}


@app.post("/api/lobbies/{key}/join", dependencies=[rate_limit("join", 20, docker_limit=80)])
def api_join(key: str, body: JoinBody):
    lobby = hub.find_code(key)
    pid, token = lobby.join(body.name)
    return {"lobby": lobby.game.id, "code": lobby.game.code, "player": pid, "token": token}


# ---------------------------------------------------------------- calls from a seat
class SeatBody(BaseModel):
    """Every call about a running game proves which player is asking."""
    token: str
    view_as: str | None = None


class PreviewBody(SeatBody):
    qid: str
    pos: list[float]
    extra: dict = {}


class AdviseBody(SeatBody):
    pos: list[float]
    limit: int = 6


class ThermoAimBody(SeatBody):
    qid: str
    start: list[float]


class ClockBody(SeatBody):
    speed: float | None = None
    jump_minutes: float | None = None


class PushBody(SeatBody):
    endpoint: str
    p256dh: str = ""
    auth: str = ""


def seat(key: str, token: str, view_as: str | None = None) -> tuple[Lobby, str]:
    """The lobby and the player this request acts as. A sandbox host may look through another seat."""
    lobby = hub.find(key)
    pid = hub.auth(lobby, token)
    game = lobby.game
    if view_as and game.sandbox and pid == game.host_id and view_as in game.players:
        pid = view_as
    return lobby, pid


PLANNING = rate_limit("planning", 3000, docker_limit=12000)     # these cost real CPU time; play stays far below


def _or_400(fn, *args):
    """Run a planning aid; a bad argument is the caller's mistake, not a server error."""
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/lobbies/{key}/clock")
async def api_clock(key: str, body: ClockBody):
    lobby, pid = seat(key, body.token)
    if pid != lobby.game.host_id or not lobby.game.sandbox:
        raise HTTPException(403, "Sandbox host only")
    if body.speed is not None:
        lobby.set_speed(body.speed)
    if body.jump_minutes:
        lobby.clock.jump(60 * body.jump_minutes)
    store.save_clocks([(lobby.game.id, lobby.clock.now(), lobby.clock.speed)])
    hub.push(lobby, force=True)
    return {"speed": lobby.clock.speed, "now": lobby.clock.now()}


@app.post("/api/lobbies/{key}/preview", dependencies=[PLANNING])
def api_preview(key: str, body: PreviewBody, request: Request):
    lobby, pid = seat(key, body.token, body.view_as)
    extra = {k: v for k, v in body.extra.items() if k != "weather"}
    if body.qid.startswith("weather."):
        extra["weather"] = lobby.weather_grid()
    return result_json(request, _or_400(lobby.game.preview, pid, body.qid, body.pos, extra))


@app.post("/api/lobbies/{key}/advise", dependencies=[PLANNING])
def api_advise(key: str, body: AdviseBody, request: Request):
    """Best questions to ask from `pos`, ranked by expected information. Seekers' own map only.
    The full ranking (every question) lets the menu mark each tile without one call per tile."""
    lobby, pid = seat(key, body.token, body.view_as)
    return result_json(request, _or_400(lobby.game.advise, pid, body.pos, max(1, min(body.limit, ADVISE_MAX_ROWS))))


@app.post("/api/lobbies/{key}/thermo_aims", dependencies=[PLANNING])
def api_thermo_aims(key: str, body: ThermoAimBody, request: Request):
    """Thermometer ends worth travelling to from `start`, each with the split it would give."""
    lobby, pid = seat(key, body.token, body.view_as)
    return result_json(request, _or_400(lobby.game.thermo_aims, pid, body.qid, body.start))


@app.post("/api/lobbies/{key}/trails")
def api_trails(key: str, body: SeatBody):
    """This round's routes the caller may see, with distance and time. Polled, not pushed:
    a route is too big to resend with every state update."""
    lobby, pid = seat(key, body.token, body.view_as)
    with lobby.game.lock:
        return lobby.game.trails_for(pid, lobby.clock.now())


@app.get("/api/push/key")
def api_push_key():
    """The server's public VAPID key, which a browser needs to subscribe."""
    return {"key": hub.pusher.vapid.public_key}


@app.post("/api/lobbies/{key}/push")
def api_push_subscribe(key: str, body: PushBody):
    lobby, pid = seat(key, body.token)
    _or_400(hub.pusher.subscribe, lobby.game.id, pid, body.endpoint, body.p256dh, body.auth)
    hub.pusher.mark(lobby.game)
    return {"ok": True}


@app.post("/api/lobbies/{key}/push/remove")
def api_push_unsubscribe(key: str, body: PushBody):
    lobby, _ = seat(key, body.token)
    hub.pusher.unsubscribe(lobby.game.id, body.endpoint)
    return {"ok": True}


@app.get("/api/lobbies/{key}/export")
def api_export(key: str, x_seat_token: str = Header("")):
    """The command log, for bug reports. The token is a header so it stays out of the access log."""
    lobby, pid = seat(key, x_seat_token)
    if pid != lobby.game.host_id:
        raise HTTPException(403, "Only the lobby host can export the command log")
    return JSONResponse({"lobby": lobby.summary(), "seed": lobby.game.seed,
                         "commands": [{"seq": s, "t": t, "pid": p, "cmd": {**c, "token": "…"} if "token" in c else c}
                                      for s, t, p, c in store.commands(lobby.game.id)]})


# ---------------------------------------------------------------- live updates
def _finite(text: str) -> float:
    """JSON allows no NaN or infinity, but Python's parser does; one in a position would reach every player."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{text} is not a number")
    return value


async def _receive(ws: WebSocket) -> dict:
    msg = json.loads(await ws.receive_text(), parse_float=_finite, parse_constant=_finite)
    if not isinstance(msg, dict):
        raise ValueError("messages are objects")
    return msg


async def _run_command(lobby: Lobby, pid: str, cmd) -> str | None:
    """Execute one player command; returns what to tell the player if it was refused."""
    try:
        # weather asks carry the live grid into the command log; players can't supply their own
        cmd = {k: v for k, v in dict(cmd).items() if k != "weather"}
        if cmd.get("type") == "ask" and str(cmd.get("qid", "")).startswith("weather."):
            cmd["weather"] = await asyncio.to_thread(lobby.weather_grid)
        await asyncio.to_thread(lobby.execute, pid, cmd)      # it may wait for the game's lock
    except GameError as e:
        return str(e)
    except (AttributeError, KeyError, ValueError, TypeError) as e:
        return f"Bad command: {e}"
    except Exception:  # noqa: BLE001 - one odd command must not drop the player's connection
        log.exception("command failed in %s: %s", lobby.game.id, cmd)
        return "That didn't work. The host's server log says why."


async def _reply(ws: WebSocket, message: dict) -> None:
    try:
        await ws.send_json(message)
    except Exception as e:  # noqa: BLE001 - each server library has its own error for "the phone just left"
        raise WebSocketDisconnect() from e


@app.websocket("/ws/{key}")
async def ws_endpoint(ws: WebSocket, key: str):
    """The player token arrives in the first message, so it stays out of the URL and the access log."""
    await ws.accept()
    try:
        hello = await asyncio.wait_for(_receive(ws), AUTH_TIMEOUT_S)
        if hello.get("type") != "auth":
            raise ValueError("authenticate first")
        lobby, pid = seat(key, str(hello.get("token") or ""))
    except WebSocketDisconnect:
        return
    except (TimeoutError, asyncio.TimeoutError):
        return await ws.close(code=WS_TOO_SLOW)      # a weak signal, not a bad seat: the app tries again
    except (ValueError, KeyError, HTTPException):
        return await ws.close(code=WS_REFUSED)
    game = lobby.game
    sandbox_host = game.sandbox and pid == game.host_id
    live = lobby.sockets[ws] = Seat(ws, pid, visible=bool(hello.get("visible", True)), patches=bool(hello.get("patches")))

    def look_through(target, god) -> None:
        if sandbox_host:
            live.god = bool(god)
            if target in game.players:
                live.view_as = target

    look_through(hello.get("view_as"), hello.get("god"))
    try:
        hub.push(lobby, force=True)
        while True:
            try:
                msg = await _receive(ws)
            except ValueError as e:
                await _reply(ws, {"type": "error", "id": None, "message": f"Bad message: {e}"})
                continue
            if msg.get("type") == "cmd":
                refused = await _run_command(lobby, live.view_as, msg.get("cmd"))
                await _reply(ws, {"type": "ok", "id": msg.get("id")} if refused is None else
                                   {"type": "error", "id": msg.get("id"), "message": refused})
                hub.push(lobby)
            elif msg.get("type") == "visibility":
                live.visible = bool(msg.get("visible"))
            elif msg.get("type") == "view_as":
                look_through(msg.get("pid"), msg.get("god"))
                hub.push(lobby, force=True)
    except WebSocketDisconnect:
        pass
    finally:
        lobby.sockets.pop(ws, None)


# ---------------------------------------------------------------- the built web app
# The page loads its own code, the map tiles, and nothing else. (The map engine fetches overlay images it
# drew itself, weather and elevation, as data: addresses.)
TILES = "https://tiles.openfreemap.org https://tile.openstreetmap.org https://s3.amazonaws.com"
PAGE_HEADERS = {**NO_CACHE, "Content-Security-Policy": "; ".join((
    "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", "worker-src 'self' blob:",
    f"img-src 'self' data: blob: {TILES}", f"connect-src 'self' data: ws: wss: {TILES}",
    "object-src 'none'", "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'"))}

if WEB_DIST.exists():
    # looked up by name, so a request can never reach any other file
    ASSETS = {f.name: f for f in (WEB_DIST / "assets").iterdir()}
    PAGES = {f.name: f for f in WEB_DIST.iterdir() if f.is_file()}

    @app.get("/assets/{name}")
    def asset(name: str, request: Request):
        if name not in ASSETS:
            raise HTTPException(404, "No such file")
        return asset_file(request, ASSETS[name])

    @app.get("/{path:path}")
    def spa(path: str):
        if path in PAGES and path != "index.html":
            # the service worker and manifest have fixed names, so they must be revalidated
            return FileResponse(PAGES[path], headers=NO_CACHE if path in ("sw.js", "manifest.webmanifest") else None)
        # The HTML names hashed assets, so a cached copy would keep serving a stale UI.
        return FileResponse(PAGES["index.html"], headers=PAGE_HEADERS)
