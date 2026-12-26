"""Player positions, the hiding zone, the end game and finds."""
from __future__ import annotations

import math

from ..units import fmt
from .model import GameError, Round

TRAIL_STEP_M = 40.0        # GPS jitter below this is not movement
TRAIL_MAX_POINTS = 2000    # per team per round; past this every other interior point is dropped
EARTH_R_M = 6_371_000.0


def _metres(a, b) -> float:
    """Great-circle distance between two [lon, lat, ...] points."""
    la1, la2 = math.radians(a[1]), math.radians(b[1])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(math.radians(b[0] - a[0]) / 2) ** 2
    return 2 * EARTH_R_M * math.asin(min(1.0, math.sqrt(h)))


class PositionsMixin:
    """Player positions, the hiding zone, the end game and finds. Mixed into `Game`."""

    def cmd_set_position(self, pid, cmd, now):
        r = self._round_playing()
        lon, lat = float(cmd["lon"]), float(cmd["lat"])
        t = self.team_of(pid)
        snap = self.snap
        if t == r.hider:
            if r.endgame_t is not None:
                return  # frozen at hiding spot
            r.hider_pos = [lon, lat]
            self._trail(r, t, lon, lat, now)
            if r.state == "seeking" and r.commit and r.move_until is None:
                d = snap.pt(lon, lat).distance(self.zone_center(r))
                if d > self.zone_radius():
                    self.emit(now, "You are outside your hiding zone.", vis="hider", kind="warn")
        elif t in r.matchups:
            r.positions[t] = [lon, lat]
            self._trail(r, t, lon, lat, now)
            if (self.settings["location_mode"] == "live" and r.state == "seeking" and r.endgame_t is None
                    and r.commit and r.move_until is None):
                d = snap.pt(lon, lat).distance(self.zone_center(r))
                if d <= self.zone_radius():
                    self._enter_endgame(r, t, now, auto=True)
        else:
            raise GameError("Spectators have no position")

    def _trail(self, r: Round, team: str, lon: float, lat: float, now: float) -> None:
        """Extend a team's route when it has moved at least TRAIL_STEP_M."""
        pts = r.trails.setdefault(team, [])
        if pts and _metres(pts[-1], (lon, lat)) < TRAIL_STEP_M:
            return
        pts.append([round(lon, 6), round(lat, 6), round(now, 1)])
        if len(pts) > TRAIL_MAX_POINTS:
            del pts[1:-1:2]
        # The command log drops position updates that changed nothing else (hub.QuietMoves checks
        # for a single version step). A trail point is state a replay must rebuild, so step twice.
        self.version += 1

    def trail_stats(self, r: Round, team: str, now: float) -> dict:
        """Distance and time for a team's route: the seekers' hunt clock, or the hider's whole round."""
        pts = r.trails.get(team, [])
        dist = sum(_metres(a, b) for a, b in zip(pts, pts[1:]))
        if team in r.matchups:
            secs = self._matchup_elapsed(r, r.matchups[team], now)
        else:
            secs = (r.end_t or now) - r.start_t
        return {"m": round(dist, 1), "s": round(max(secs, 0.0), 1)}

    def trails_for(self, pid: str, now: float) -> dict:
        """Routes this player may see. Seekers never see the hider's route before the round is over."""
        r = self.round
        if r is None:
            return {"round": None, "teams": {}}
        t = self.team_of(pid)
        if r.state == "over" or t == r.hider or t not in r.matchups:
            teams = list(r.trails)
        else:
            vis = r.seekers if self.settings["answer_visibility"] == "broadcast" else [t]
            teams = [x for x in r.trails if x in vis]
        return {"round": r.idx, "teams": {x: {"path": [p[:2] for p in r.trails[x]], **self.trail_stats(r, x, now)}
                                          for x in teams}}

    def cmd_commit_station(self, pid, cmd, now):
        r = self._require_hider(pid)
        snap = self.snap
        if r.state == "seeking" and r.move_until is None:
            raise GameError("You can only commit during the hiding period or a Move")
        if self.free_anchor:
            pt = cmd.get("point") or r.hider_pos
            if not pt:
                raise GameError("Tap the map to place your zone centre")
            if not self.play_geom().covers(snap.pt(*pt)):
                raise GameError("Your zone centre must be inside the play bounds")
            if r.hider_pos and self.settings["location_mode"] == "live":
                d = snap.pt(*r.hider_pos).distance(snap.pt(*pt))
                if d > self.zone_radius():
                    raise GameError("Be inside the zone you commit to")
            self._commit(r, None, now, point=[float(pt[0]), float(pt[1])])
            if r.move_until is not None:
                self._end_move(r, now)
            return
        sid = cmd.get("station")
        if sid not in snap.stations:
            raise GameError("Not an in-play station")
        if snap.station_pt[sid].buffer(self.zone_radius()).intersection(self.play_geom()).area <= 1:
            raise GameError("That station is outside the play bounds")
        if r.hider_pos and self.settings["location_mode"] == "live":
            d = snap.pt(*r.hider_pos).distance(snap.station_pt[sid])
            if d > self.zone_radius():
                raise GameError(f"You are {fmt(d, self.settings['units'])} from that station; "
                                f"get within {fmt(self.zone_radius(), self.settings['units'])}")
        self._commit(r, sid, now)
        if r.move_until is not None:
            self._end_move(r, now)

    def cmd_enter_zone(self, pid, cmd, now):
        r = self._round_playing()
        if self.team_of(pid) == r.hider:
            team = self._hunting_team(r, cmd.get("team"))
        else:
            team = self._require_seeker(pid)[1].team
        if r.state != "seeking":
            raise GameError("Seeking hasn't started")
        self._enter_endgame(r, team, now)

    def _hunting_team(self, r: Round, team) -> str:
        """The seeker team a hider names; with one team still hunting the name can be left out."""
        hunting = [t for t, m in r.matchups.items() if m.end_t is None]
        if team is None and len(hunting) == 1:
            return hunting[0]
        if team not in hunting:
            raise GameError("Pick a team that is still hunting")
        return team

    def _enter_endgame(self, r: Round, team: str, now: float, auto: bool = False):
        if r.endgame_t is not None:
            return
        r.endgame_t = now
        r.hider_spot = list(r.hider_pos) if r.hider_pos else None
        self.emit(now, f"END GAME: {self.teams[team]['name']} entered the hiding zone"
                  f"{' (detected)' if auto else ''}. Hider, freeze at your spot.", kind="endgame")

    def cmd_call(self, pid, cmd, now):
        """End this player's hunt. The hider calling it ends the round; a seeker calling it is a find."""
        r = self._round_playing()
        if r.state != "seeking":
            raise GameError("Call it once seeking has started")
        t = self.team_of(pid)
        if t == r.hider and cmd.get("team") is not None:
            self._mark_found(r, r.matchups[self._hunting_team(r, cmd["team"])], now)
            if all(m.end_t is not None for m in r.matchups.values()):
                self._end_round(r, now)
            return
        if t == r.hider:
            for m in r.matchups.values():
                if m.end_t is None:
                    m.end_t = now
                    m.found = True
            if r.endgame_t is None:
                r.endgame_t = now
                r.hider_spot = list(r.hider_pos) if r.hider_pos else None
            self.emit(now, f"{self.teams[t]['name']} called it. The round is over.", kind="found")
            self._end_round(r, now)
            return
        if t not in r.matchups:
            raise GameError("Only someone in this round can call it")
        self.cmd_found(pid, cmd, now)
        if all(m.end_t is not None for m in r.matchups.values()) and r.state != "over":
            self._end_round(r, now)

    def cmd_end_game(self, pid, cmd, now):
        self._require_host(pid)
        r = self.round
        if self.phase == "playing" and r and r.state != "over":
            for m in r.matchups.values():
                if m.end_t is None:
                    m.end_t = now
            if r.state == "hiding":
                r.seek_start_t = now
            self.order = self.order[: len(self.rounds)]
            self._end_round(r, now)
        self.phase = "finished"
        self.next_round_t = None
        if not any(e["kind"] == "game_end" for e in self.log[-3:]):
            self.emit(now, "The host ended the game.", kind="game_end")

    def cmd_found(self, pid, cmd, now):
        r, m = self._require_seeker(pid)
        if r.state != "seeking":
            raise GameError("Seeking hasn't started")
        if m.end_t is not None:
            raise GameError("Your hunt is already over")
        self._mark_found(r, m, now)

    def _mark_found(self, r: Round, m, now: float):
        m.end_t = now
        m.found = True
        if r.endgame_t is None:
            self._enter_endgame(r, m.team, now)
        self.emit(now, f"FOUND! {self.teams[m.team]['name']} found {self.teams[r.hider]['name']} after "
                  f"{self._matchup_elapsed(r, m, now) / 60:.1f} min.", kind="found")
        if not self.racing():
            return
        losers = [o for o in r.matchups.values() if o.end_t is None]
        for o in losers:
            o.end_t = now
        spot = r.hider_spot or r.hider_pos
        if losers and spot and self.rules >= 4:
            near = self.snap.stations[self.snap.nearest_station(self.snap.pt(*spot))]["name"]
            names = ", ".join(self.teams[o.team]["name"] for o in losers)
            self.emit(now, f"{self.teams[m.team]['name']} won the race. {names}: your hunt is over; "
                      f"head to the hider near {near}.", kind="found", data={"spot": list(spot)})
