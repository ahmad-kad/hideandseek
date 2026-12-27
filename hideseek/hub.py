"""Lobbies in memory: each game with its clock, command log and connected sockets, and the hub that
restores them at start, ticks them, and pushes each player's view."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import sqlite3
import time
import zlib

from fastapi import HTTPException, WebSocket

from . import weather
from .discord_notify import Notifier
from .engine import CALIFORNIA, Game, GameError
from .game_configs import CONFIGS
from .live import SEND_TIMEOUT_S, Encoder, Seat
from .sim import Sim
from .store import Store
from .webpush import PushNotifier

log = logging.getLogger("hideseek")
SLOW_EVERY = 15          # beats (seconds) between ticks of a running game nobody is watching
GUIDED_SPEED = 10         # a bot answers in seconds, not minutes
GUIDED_STEP_S = 10
CLOCK_SAVE_EVERY = 10    # beats between saving every running game's clock (one transaction)
NEW_LOBBY_SIZE = "medium"
MAX_PEOPLE = 64           # per lobby, spectators included
WS_DROPPED = 4408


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
        self.sockets: dict[WebSocket, Seat] = {}
        self.encoder = Encoder()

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

    def start_guided(self) -> None:
        """A practice game already at its first decision: one bot has hidden, and the host is the only seeker."""
        g, host = self.game, self.game.host_id
        team = g.active_teams()[0]
        for cmd in ({"type": "update_settings", "settings": {"teams": 2, "hiding_period_min": 20}}, {"type": "join_team", "team": team},
                    {"type": "add_bots", "per_team": 1}, {"type": "start", "force": True, "hides_last": team}):
            self.execute(host, cmd)
        now = self.clock.now()
        while g.round.state == "hiding":             # play the hiding period through at once
            now += GUIDED_STEP_S
            with g.lock:
                g.tick(now)
                self.sim.step(now)
        self.clock.jump(now - self.clock.now())
        self.set_speed(GUIDED_SPEED)

    def join(self, name: str) -> tuple[str, str]:
        with self.game.lock:
            if sum(not p.is_bot for p in self.game.players.values()) >= MAX_PEOPLE:
                raise GameError("This lobby is full")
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


class Hub:
    def __init__(self, store: Store):
        self.store = store
        self.lobbies: dict[str, Lobby] = {}
        self.notifier = Notifier()
        self.pusher = PushNotifier(store)
        self.tasks: set[asyncio.Task] = set()

    def restore(self):
        """Rebuild every saved lobby. One that can't be rebuilt is left in the database and skipped, so it
        never keeps the others from starting."""
        dropped = 0
        for row in self.store.lobbies():
            try:
                dropped += self._replay(*row)
            except Exception:  # noqa: BLE001
                log.exception("could not restore lobby %s", row[0])
        if dropped:
            log.info("compacted %d superseded position rows%s", dropped,
                     ", file rewritten" if self.store.vacuum_if_sparse() else "")
        log.info("restored %d lobbies", len(self.lobbies))

    def _replay(self, lid, name, host_name, host_token, sandbox, seed, created, clock_t, speed, rules, code) -> int:
        """Replay one lobby, compacting runs of quiet moves the same way `Lobby.execute` does live (logs
        written before that rule existed, or by a crash mid-run, shrink on the next start)."""
        g = Game(lid, name, host_name, sandbox=bool(sandbox), seed=seed, rules=rules)
        if code:
            g.code = code
        g.players[g.host_id].token = host_token
        seq, last_t = 0, 0.0
        quiet, superseded = QuietMoves(), []
        failed = 0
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
            except Exception:  # noqa: BLE001 - saved by an older version that checked less
                quiet.reset()
                failed += 1
                if failed == 1:
                    log.exception("replay %s #%s failed", lid, seq)
        if failed:
            log.warning("replay %s: %d commands failed", lid, failed)
        self.store.drop(lid, superseded)
        lobby = Lobby(g, self.store, Clock(max(clock_t or 0.0, last_t), speed or 1.0), seq)
        lobby.quiet = quiet
        lobby.sim.last_t = lobby.clock.now()
        g.note_speed(speed or 1.0, lobby.clock.now())
        self.lobbies[lid] = lobby
        self.notifier.sent_upto[lid] = len(g.log)
        self.pusher.mark(g)
        return len(superseded)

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

    def push(self, lobby: Lobby, force: bool = False) -> None:
        """Bring every connected player up to date, without waiting for any of their phones."""
        for ws, seat in list(lobby.sockets.items()):
            self._spawn(self._update(lobby, ws, seat, force))

    async def _update(self, lobby: Lobby, ws: WebSocket, seat: Seat, force: bool) -> None:
        if not await seat.update(lobby, force):
            lobby.sockets.pop(ws, None)
            with contextlib.suppress(Exception):          # so the app notices, and reconnects
                await asyncio.wait_for(ws.close(code=WS_DROPPED), SEND_TIMEOUT_S)

    def _spawn(self, work) -> asyncio.Task:
        """Run in the background. The event loop only holds weak references, so keep one here."""
        task = asyncio.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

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
        """One beat a second. Each lobby has its own task, so a long turn in one game holds up no other."""
        beat = 0
        beating: dict[str, asyncio.Task] = {}
        while True:
            await asyncio.sleep(1.0)
            beat += 1
            for lid, lobby in list(self.lobbies.items()):
                if lid not in beating or beating[lid].done():
                    beating[lid] = self._spawn(self._beat(lobby, beat))
            if beat % CLOCK_SAVE_EVERY == 0:
                clocks = [(l.game.id, l.clock.now(), l.clock.speed) for l in self.lobbies.values() if l.game.phase == "playing"]
                try:
                    await asyncio.to_thread(self.store.save_clocks, clocks)
                except sqlite3.Error:
                    log.exception("saving clocks failed")

    @staticmethod
    def _tick(lobby: Lobby) -> None:
        with lobby.game.lock:
            now = lobby.clock.now()
            lobby.game.tick(now)
            lobby.sim.step(now)

    async def _beat(self, lobby: Lobby, beat: int) -> None:
        """One second of one lobby: tick, push, notify."""
        g = lobby.game
        try:
            if self._due(lobby, beat):
                await asyncio.to_thread(self._tick, lobby)
        except Exception:  # noqa: BLE001 - still push and notify
            log.exception("tick failed in %s", g.id)
        try:
            self.push(lobby, force=(beat % 5 == 0))
            if beat % 2 == 0 and len(g.log) > self.notifier.sent_upto.get(g.id, 0) and g.settings.get("webhooks"):
                self._spawn(self.notifier.flush(g.id, g))
            if beat % 2 == 0 and self.pusher.due(g):
                # a player with the app in front already got the in-page alert
                awake = {seat.pid for seat in lobby.sockets.values() if seat.visible}
                self._spawn(self.pusher.flush(g, awake))
        except Exception:  # noqa: BLE001 - one game's trouble must not stop everyone's clock
            log.exception("beat failed in %s", g.id)
