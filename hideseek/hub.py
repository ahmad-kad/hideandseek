"""Lobbies in memory: each game with its clock, command log and connected sockets, and the hub that
restores them at start, ticks them, and pushes each player's view."""
from __future__ import annotations

import asyncio
import json as _json
import logging
import re
import secrets
import sqlite3
import time
import zlib

from fastapi import HTTPException, WebSocket

from . import weather
from .discord_notify import Notifier
from .engine import CALIFORNIA, Game, GameError
from .game_configs import CONFIGS
from .sim import Sim
from .store import Store
from .views import round_clock, view_for
from .webpush import PushNotifier

log = logging.getLogger("hideseek")
SLOW_EVERY = 15          # beats (seconds) between ticks of a running game nobody is watching
CLOCK_SAVE_EVERY = 10    # beats between saving every running game's clock (one transaction)
NEW_LOBBY_SIZE = "medium"


class Clock:
    """Game time in seconds. Runs at `speed`× real time (sandbox lobbies can change it)."""

    def __init__(self, t0: float = 0.0, speed: float = 1.0):
        self.g0, self.m0, self.speed = t0, time.monotonic(), speed

    def now(self) -> float:
        return self.g0 + (time.monotonic() - self.m0) * self.speed

    def set_speed(self, speed: float):
        self.g0, self.m0, self.speed = self.now(), time.monotonic(), speed

    def jump(self, seconds: float):
        self.g0 += seconds


class QuietMoves:
    """Keeps the command log to one row per player for runs of quiet moves.

    A quiet move is a position update that changed nothing but that player's position: no tick
    fired, no log line (zone warning, end game). While only quiet moves happen, they commute and
    each supersedes the same player's previous one, so replaying just the latest per player gives
    the same game. Positions are ~98% of all commands, one per player per second."""

    def __init__(self):
        self.rows: dict[str, int] = {}   # pid -> seq of their latest quiet move
        self.version: int | None = None  # game version right after the last row, if it was quiet

    def reset(self) -> None:
        self.rows.clear()
        self.version = None

    def note(self, game: Game, pid: str, cmd: dict, version_before: int, log_before: int, seq: int) -> int | None:
        """Record that row `seq` was just applied; return the row it supersedes, if any."""
        quiet = (cmd.get("type") == "set_position" and game.version == version_before + 1
                 and len(game.log) == log_before)
        if not quiet:
            self.reset()
            return None
        if self.version != version_before:      # something else happened since the last row
            self.rows.clear()
        old = self.rows.pop(pid, None)
        self.rows[pid] = seq
        self.version = game.version
        return old


class Lobby:
    def __init__(self, game: Game, store: Store, clock: Clock, seq: int = 0):
        self.game = game
        self.store = store
        self.clock = clock
        self.seq = seq
        self.quiet = QuietMoves()
        self.slot = zlib.crc32(game.id.encode()) % SLOW_EVERY   # this lobby's beat in the slow loop
        self.sim = Sim(game, seed=game.seed ^ 0xBEEF, executor=self.execute)
        self.sockets: dict[WebSocket, dict] = {}
        self.views: dict = {}            # encoded views for the current game version (Hub._state_message)
        self.fragments: dict = {}        # reusable JSON pieces of those views (_Fragments)

    def execute(self, pid: str, cmd: dict, now: float | None = None):
        now = self.clock.now() if now is None else now
        g = self.game
        with g.lock:                             # joins arrive on worker threads and share `seq`
            v0, n0 = g.version, len(g.log)
            g.handle(pid, cmd, now)              # raises GameError before anything is logged
            if cmd.get("type") == "set_speed":
                self.clock.set_speed(g.clock_speed)
            self.seq += 1
            old = self.quiet.note(g, pid, cmd, v0, n0, self.seq)
            self.store.append(g.id, self.seq, now, pid, cmd, replaces=old)

    def weather_grid(self) -> dict:
        """The live weather grid for this lobby's map (cached across lobbies; may hit the network)."""
        snap = self.game.snap
        try:
            return weather.CACHE.grid(snap.id, snap.weather_bounds())
        except weather.WeatherError as e:
            raise GameError(str(e)) from e

    def set_speed(self, speed: float):
        """Sandbox clock speed. Logged because it stretches answer windows: a replay that missed it
        would time questions out at other moments and drift away from the game that was played."""
        self.execute(self.game.host_id, {"type": "set_speed", "speed": speed})

    def join(self, name: str) -> tuple[str, str]:
        with self.game.lock:
            p = self.game.add_player(name)
            self.quiet.reset()
            self.seq += 1
            self.store.append(self.game.id, self.seq, self.clock.now(), p.id,
                              {"type": "_join", "name": p.name, "token": p.token})
        return p.id, p.token

    def summary(self, public: bool = False) -> dict:
        g = self.game
        with g.lock:
            players = list(g.players.values())
        out = {"name": g.name, "phase": g.phase, "sandbox": g.sandbox,
               "players": sum(1 for p in players if not p.is_bot),
               "bots": sum(1 for p in players if p.is_bot),
               "map": g.settings["map_id"], "preset": g.settings["preset"], "speed": self.clock.speed}
        if not public:
            out = {"id": g.id, "code": g.code, **out}
        return out


_FRAG_KEY = secrets.token_hex(12)    # unguessable, so no player-typed text can pose as a fragment
_FRAG_RE = re.compile(r'"\\u0000' + _FRAG_KEY + r'(\d+)\\u0000"')


class _Fragments:
    """JSON encoding that reuses already-encoded pieces of a view.

    Log entries and carved-map regions are the bulk of a view (~40 KB) and are replaced, never
    edited, so their JSON text is kept per lobby (keyed by object identity, holding the object
    so the id can't be reused) and dropped into place instead of being encoded again."""

    def __init__(self, lobby: "Lobby"):
        self.store = lobby.fragments
        self.used = lobby.views["used"]
        self.pieces: list[str] = []

    def cached(self, obj) -> str:
        hit = self.store.get(id(obj))
        if hit is None or hit[0] is not obj:
            hit = self.store[id(obj)] = (obj, _json.dumps(obj, separators=(",", ":")))
        self.used.add(id(obj))
        self.pieces.append(hit[1])
        return f"\x00{_FRAG_KEY}{len(self.pieces) - 1}\x00"

    def dumps(self, value) -> str:
        return _FRAG_RE.sub(lambda m: self.pieces[int(m.group(1))], _json.dumps(value, separators=(",", ":")))


class Hub:
    def __init__(self, store: Store):
        self.store = store
        self.lobbies: dict[str, Lobby] = {}
        self.notifier = Notifier()
        self.pusher = PushNotifier(store)

    def restore(self):
        """Replay every lobby, compacting runs of quiet moves the same way `Lobby.execute` does live
        (logs written before that rule existed, or by a crash mid-run, shrink on the next start)."""
        dropped = 0
        for lid, name, host_name, host_token, sandbox, seed, created, clock_t, speed, rules, code in self.store.lobbies():
            g = Game(lid, name, host_name, sandbox=bool(sandbox), seed=seed, rules=rules)
            if code:
                g.code = code
            g.players[g.host_id].token = host_token
            seq, last_t = 0, 0.0
            quiet, superseded = QuietMoves(), []
            for seq, t, pid, cmd in self.store.commands(lid):
                last_t = t
                v0, n0 = g.version, len(g.log)
                try:
                    if cmd["type"] == "_join":
                        g.add_player(cmd["name"], token=cmd["token"])
                        quiet.reset()
                    else:
                        g.handle(pid, cmd, t)
                        old = quiet.note(g, pid, cmd, v0, n0, seq)
                        if old is not None:
                            superseded.append(old)
                except GameError as e:
                    quiet.reset()
                    log.warning("replay %s #%s: %s", lid, seq, e)
            self.store.drop(lid, superseded)
            dropped += len(superseded)
            lobby = Lobby(g, self.store, Clock(max(clock_t or 0.0, last_t), speed or 1.0), seq)
            lobby.quiet = quiet
            lobby.sim.last_t = lobby.clock.now()
            g.note_speed(speed or 1.0, lobby.clock.now())
            self.lobbies[lid] = lobby
            self.notifier.sent_upto[lid] = len(g.log)
            self.pusher.mark(g)
        if dropped:
            log.info("compacted %d superseded position rows%s", dropped,
                     ", file rewritten" if self.store.vacuum_if_sparse() else "")
        log.info("restored %d lobbies", len(self.lobbies))

    def create(self, name: str, host_name: str, sandbox: bool, config: str | None = None) -> tuple[Lobby, str, str]:
        lid = secrets.token_hex(4)
        seed = secrets.randbits(31)
        g = Game(lid, name or "Hide X Hunt", host_name, sandbox=sandbox, seed=seed)
        # Independent of the lobby id, which appears in the page URL after someone joins.
        g.code = self._fresh_code()
        host = g.players[g.host_id]
        self.store.create_lobby(lid, g.name, host.name, host.token, sandbox, seed, time.time(), rules=g.rules, code=g.code)
        lobby = Lobby(g, self.store, Clock(0.0, 1.0))
        self.lobbies[lid] = lobby
        # New-lobby defaults go through the command log, not Game's defaults: restored games replay
        # from those defaults, so changing them would silently rewrite games already played.
        # Medium is the smallest size that deals tentacles.
        defaults = {"size": NEW_LOBBY_SIZE, **(CONFIGS[config]["settings"] if config else {})}
        if defaults.get("map_id", g.settings["map_id"]) == "san_jose":
            defaults["play_bounds"] = CALIFORNIA
        lobby.execute(host.id, {"type": "update_settings", "settings": defaults})
        return lobby, host.id, host.token

    def find(self, key: str) -> Lobby:
        key = key.strip()
        if key in self.lobbies:
            return self.lobbies[key]
        return self.find_code(key)

    def find_code(self, code: str) -> Lobby:
        """Join looks up the boarding code only. The lobby id is not a join secret: it is in the URL."""
        code = code.strip().upper()
        for l in self.lobbies.values():
            if l.game.code == code:
                return l
        raise HTTPException(404, "No lobby with that code")

    def _fresh_code(self) -> str:
        alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
        taken = {l.game.code for l in self.lobbies.values()}
        for _ in range(32):
            code = "".join(secrets.choice(alphabet) for _ in range(8))
            if code not in taken:
                return code
        raise HTTPException(500, "Could not allocate a lobby code")

    def auth(self, lobby: Lobby, token: str) -> str:
        for p in lobby.game.players.values():
            if secrets.compare_digest(p.token.encode(), token.encode()):
                return p.id
        raise HTTPException(403, "Bad token")

    async def push(self, lobby: Lobby, force: bool = False):
        now = lobby.clock.now()
        dead = []
        for ws, info in list(lobby.sockets.items()):
            if not force and info.get("version") == lobby.game.version:
                continue
            info["version"] = lobby.game.version
            try:
                text = self._state_message(lobby, info, now)
            except Exception:  # noqa: BLE001 - a view that can't be built is a bug to log, not a dead socket
                log.exception("view failed in %s", lobby.game.id)
                continue
            try:
                await ws.send_text(text)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            lobby.sockets.pop(ws, None)

    @staticmethod
    def _state_message(lobby: Lobby, info: dict, now: float) -> str:
        """{"type": "state", "view": ...} as JSON text.

        A view only changes when the game version does, except for `now` and the round clock.
        So each (seat, god) view is built and encoded once per version without those, with
        "round" as its last key, and every push (the 5-second clock refreshes included) appends
        the live values to the cached text instead of rebuilding and re-encoding ~40 KB."""
        with lobby.game.lock:
            return Hub._build_state(lobby, info, now)

    @staticmethod
    def _build_state(lobby: Lobby, info: dict, now: float) -> str:
        g = lobby.game
        cache = lobby.views
        if cache.get("version") != g.version:
            # keep only fragments the last version's views used: old regions and log lines that
            # scrolled out of every view would otherwise pile up for the whole game
            used = cache.get("used", set())
            lobby.fragments = {k: v for k, v in lobby.fragments.items() if k in used}
            cache.clear()
            cache["version"] = g.version
            cache["used"] = set()
        key = (info["view_as"], info["god"])
        body = cache.get(key)
        if body is None:
            view = view_for(g, info["view_as"], now, god=info["god"])
            del view["now"]
            frags = _Fragments(lobby)
            view["log"] = [frags.cached(e) for e in view["log"]]
            rnd = view.pop("round", None)
            if rnd is not None:
                del rnd["clock"]
                rnd["regions"] = {k: frags.cached(v) for k, v in rnd["regions"].items()}
                view["round"] = rnd          # last key: its closing brace is the second-to-last char
            body = cache[key] = (frags.dumps(view), rnd is not None)
        text, has_round = body
        if has_round:
            clock = _json.dumps(round_clock(g, g.round, now), separators=(",", ":"))
            text = text[:-2] + ',"clock":' + clock + "}}"
        live = _json.dumps({"now": now, "speed": lobby.clock.speed, "real_pid": info["pid"]}, separators=(",", ":"))
        return '{"type":"state","view":' + text[:-1] + "," + live[1:] + "}"

    @staticmethod
    def _due(lobby: Lobby, beat: int) -> bool:
        """Whether a lobby's game should tick on this beat.

        Fast loop: anyone watching, or bots playing (they move every second). Slow loop: a running
        game nobody watches ticks every SLOW_EVERY beats, spread round-robin over the beats so idle
        lobbies never all wake together; its events still reach webhooks, and a command ticks the
        game itself first, so nothing is ever late. Lobbies that aren't playing never tick."""
        g = lobby.game
        if g.phase != "playing":
            return False
        if lobby.sockets or any(p.is_bot for p in g.players.values()):
            return True
        return (beat + lobby.slot) % SLOW_EVERY == 0

    async def loop(self):
        beat = 0
        while True:
            await asyncio.sleep(1.0)
            beat += 1
            clocks = []
            for lobby in list(self.lobbies.values()):
                try:
                    clocks += await self._beat(lobby, beat)
                except Exception:  # noqa: BLE001 - one game's trouble must not stop everyone's clock
                    log.exception("beat failed in %s", lobby.game.id)
            try:
                self.store.save_clocks(clocks)
            except sqlite3.Error:
                log.exception("saving clocks failed")

    async def _beat(self, lobby: Lobby, beat: int) -> list[tuple]:
        """One second of one lobby: tick, push, notify. Returns its clock when it is due to be saved."""
        g = lobby.game
        if self._due(lobby, beat):
            now = lobby.clock.now()
            try:
                with g.lock:
                    g.tick(now)
                    lobby.sim.step(now)
            except Exception:  # noqa: BLE001 - still push, notify and save this lobby's clock
                log.exception("tick failed in %s", g.id)
        if lobby.sockets:
            await self.push(lobby, force=(beat % 5 == 0))
        if (beat % 2 == 0 and len(g.log) > self.notifier.sent_upto.get(g.id, 0)
                and (g.settings.get("webhooks") or {})):
            asyncio.create_task(self.notifier.flush(g.id, g))
        if beat % 2 == 0 and self.pusher.due(g):
            # a player with the app in front already got the in-page alert
            awake = {info["pid"] for info in lobby.sockets.values() if info.get("visible", True)}
            asyncio.create_task(self.pusher.flush(g, awake))
        due = g.phase == "playing" and beat % CLOCK_SAVE_EVERY == 0
        return [(g.id, lobby.clock.now(), lobby.clock.speed)] if due else []
