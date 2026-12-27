"""Live updates: what each connected player is sent, and when.

A view is ~100 KB on a real map, mostly the carved regions and the question list, and only a few KB of it
changes from one second to the next. So a view is encoded once per game version as named pieces, and each
socket is sent only the pieces that differ from what it already has."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING

from fastapi import WebSocket

from .views import round_clock, view_for

if TYPE_CHECKING:
    from .hub import Lobby

log = logging.getLogger("hideseek")
SEND_TIMEOUT_S = 10      # a phone that takes longer to accept one update is treated as gone
GROUPS = ("view", "round", "regions")       # view.*, view.round.*, view.round.regions.*

Pieces = dict[str, dict[str, str]]          # group -> name -> JSON text


def _dumps(value) -> str:
    return json.dumps(value, separators=(",", ":"))


def _object(texts: dict[str, str]) -> str:
    return "{" + ",".join(f"{_dumps(k)}:{text}" for k, text in texts.items()) + "}"


class Encoder:
    """One lobby's views as JSON pieces, built once per game version and seat."""

    def __init__(self):
        self.version: int | None = None
        self.views: dict[tuple, Pieces] = {}
        self.regions: dict[int, tuple] = {}     # id -> (region, text): a region is replaced, never edited

    def _region(self, region: dict) -> str:
        hit = self.regions.get(id(region))
        if hit is None or hit[0] is not region:
            hit = self.regions[id(region)] = (region, _dumps(region))
        return hit[1]

    def pieces(self, game, pid: str, god: bool, now: float) -> Pieces:
        if self.version != game.version:
            self.version = game.version
            self.views.clear()
            if len(self.regions) > 16:          # old rounds' maps
                self.regions.clear()
        key = (pid, god)
        if key not in self.views:
            view = view_for(game, pid, now, god=god)
            del view["now"]
            rnd = view.get("round")
            regions = {}
            if rnd is not None:
                del view["round"], rnd["clock"]
                regions = {k: self._region(v) for k, v in rnd.pop("regions").items()}
            self.views[key] = {"view": {k: _dumps(v) for k, v in view.items()},
                               "round": {k: _dumps(v) for k, v in (rnd or {}).items()}, "regions": regions}
        return self.views[key]


def full_message(pieces: Pieces) -> str:
    view = dict(pieces["view"])
    if pieces["round"]:
        view["round"] = _object({**pieces["round"], "regions": _object(pieces["regions"])})
    return f'{{"type":"state","view":{_object(view)}}}'


def patch_message(old: Pieces, new: Pieces) -> str | None:
    """Only what changed, or None when a name came or went and the whole view has to be sent."""
    if any(old[g].keys() != new[g].keys() for g in GROUPS):
        return None
    changed = {g: {k: t for k, t in new[g].items() if old[g][k] != t} for g in GROUPS}
    return '{"type":"patch",' + ",".join(f'"{g}":{_object(c)}' for g, c in changed.items()) + "}"


class Seat:
    """One connected socket: whose view it shows, and what it has already been sent."""

    def __init__(self, ws: WebSocket, pid: str, visible: bool, patches: bool):
        self.ws, self.pid, self.visible = ws, pid, visible
        self.patches = patches                  # an app from before patches existed gets whole views
        self.view_as, self.god = pid, False
        self.version: int | None = None
        self.sent: Pieces | None = None
        self.sending = asyncio.Lock()
        self.missed = False                     # an update came due while one was being sent

    def _message(self, lobby: "Lobby") -> str:
        game = lobby.game
        with game.lock:
            now = lobby.clock.now()
            base = lobby.encoder.pieces(game, self.view_as, self.god, now)
            self.version = game.version
            live = {"now": _dumps(now), "speed": _dumps(lobby.clock.speed), "real_pid": _dumps(self.pid)}
            pieces = {**base, "view": {**base["view"], **live}}
            if base["round"]:
                pieces["round"] = {**base["round"], "clock": _dumps(round_clock(game, game.round, now))}
        text = patch_message(self.sent, pieces) if self.patches and self.sent else None
        self.sent = pieces
        return text or full_message(pieces)

    async def update(self, lobby: "Lobby", force: bool) -> bool:
        """Send the latest view if it is due. False means the connection is gone.

        A slow phone holds up only itself: while one send is under way later ones are skipped,
        and one more afterwards carries whatever is newest by then."""
        if self.sending.locked():
            self.missed = True
            return True
        alive = await self._send(lobby, force)
        while alive and self.missed:
            self.missed = False
            alive = await self._send(lobby, True)
        return alive

    async def _send(self, lobby: "Lobby", force: bool) -> bool:
        async with self.sending:
            if not force and self.version == lobby.game.version:
                return True
            try:
                # on a thread: this waits for the game's lock, which a preview or a bot's turn may hold
                text = await asyncio.to_thread(self._message, lobby)
            except Exception:  # noqa: BLE001 - a view that can't be built is a bug to log, not a dead socket
                log.exception("view failed in %s", lobby.game.id)
                return True
            try:
                await asyncio.wait_for(self.ws.send_text(text), SEND_TIMEOUT_S)
                return True
            except Exception:  # noqa: BLE001 - closed, or too slow to keep
                return False
