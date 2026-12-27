"""Simulated teams. A team is driven by the sim only if every player on it is a bot.

Bots issue ordinary commands through Game.handle, so they exercise exactly the
same code path as people and their actions land in the command log.
Seekers 'search' in the end game using the true hider spot (a stand-in for
walking around and looking), so end games are short but realistic in shape.
"""
from __future__ import annotations

import math
import random
import time

import httpx
import shapely.geometry as sg
from shapely.geometry import Point

from .config import OSRM_URL
from .engine import TRAVEL_MODES, Game, GameError

WALK_MPS = 4_500 / 3600
SEARCH_MPS = 1_500 / 3600
SEARCH_S = 180                  # how long a person looks around a bot's zone before the bot says "you found me"
REACH_MARGIN = 0.8              # share of the hiding period's straight-line reach a hider bot plans on
VIA_STEP_M = 60.0               # road vertices closer together than this aren't worth a trail point
VIA_MAX_PER_TICK = 40           # bounds the commands one sped-up tick can log
_ROUTE_CACHE: dict[tuple[str, float, float, float, float], tuple[list[list[float]], list[float] | None] | None] = {}
_OSRM_BACKOFF_UNTIL = 0.0


def fetch_road_route(
    start: list[float], end: list[float], profile: str = "driving"
) -> tuple[list[list[float]], list[float] | None] | None:
    """Road/foot polyline + per-segment travel durations (s) via OSRM, cached; None if offline."""
    global _OSRM_BACKOFF_UNTIL
    if not OSRM_URL:
        return None
    prof = "foot" if profile == "foot" else "driving"
    key = (prof, round(start[0], 4), round(start[1], 4), round(end[0], 4), round(end[1], 4))
    if key in _ROUTE_CACHE:
        return _ROUTE_CACHE[key]
    now = time.monotonic()
    if now < _OSRM_BACKOFF_UNTIL:
        return None
    url = f"{OSRM_URL.rstrip('/')}/route/v1/{prof}/{start[0]:.5f},{start[1]:.5f};{end[0]:.5f},{end[1]:.5f}"
    try:
        r = httpx.get(url, params={"overview": "full", "geometries": "geojson", "annotations": "duration"},
                      headers={"User-Agent": "hide-seek-atlas/0.4"}, timeout=3.0)
        r.raise_for_status()
        routes = r.json().get("routes") or []
        coords = routes[0]["geometry"]["coordinates"] if routes else []
        res = None
        if len(coords) >= 2:
            raw_durs = (routes[0].get("legs") or [{}])[0].get("annotation", {}).get("duration") or []
            durs = [max(0.0, float(x)) for x in raw_durs] if len(raw_durs) == len(coords) - 1 else None
            res = ([[float(c[0]), float(c[1])] for c in coords], durs)
        if len(_ROUTE_CACHE) > 512:
            _ROUTE_CACHE.clear()
        _ROUTE_CACHE[key] = res
        return res
    except Exception:
        _OSRM_BACKOFF_UNTIL = now + 30.0
        return None


class Sim:
    def __init__(self, game: Game, seed: int = 1, executor=None):
        self.g = game
        self.exec = executor or (lambda pid, cmd, now: game.handle(pid, cmd, now))
        self.rng = random.Random(seed)
        self.last_t: float | None = None
        self.state: dict[str, dict] = {}

    def bot_teams(self) -> list[str]:
        out = []
        for tid in self.g.active_teams():
            ps = self.g.teams[tid]["players"]
            if ps and all(self.g.players[p].is_bot for p in ps):
                out.append(tid)
        return out

    def _pid(self, tid: str) -> str:
        return self.g.teams[tid]["players"][0]

    def _do(self, tid: str, cmd: dict, now: float) -> bool:
        try:
            self.exec(self._pid(tid), cmd, now)
            return True
        except GameError:
            return False

    @property
    def travel_mps(self) -> float:
        return TRAVEL_MODES[self.g.settings.get("travel_mode", "transit")]["speed_kmh"] * 1000 / 3600

    def _travel(self, tid: str, cur, target, mps, dt, now: float, st: dict):
        """Move one tick and report it. On a sped-up clock one tick covers kilometres of road, so the
        road vertices passed on the way are reported too; otherwise the trail draws chords across blocks."""
        st.pop("_via", None)
        pos, arrived = self._move_toward(cur, target, mps, dt, st)
        via = st.pop("_via", None) or []
        snap = self.g.snap
        last = snap.pt(*cur)
        sent = 0
        for v in via[:-1] if via and via[-1] == pos else via:
            p = snap.pt(*v)
            if p.distance(last) < VIA_STEP_M:
                continue
            self._do(tid, {"type": "set_position", "lon": v[0], "lat": v[1]}, now)
            last, sent = p, sent + 1
            if sent >= VIA_MAX_PER_TICK:
                break
        self._do(tid, {"type": "set_position", "lon": pos[0], "lat": pos[1]}, now)
        return pos, arrived

    def _move_toward(self, cur, target, mps, dt, st: dict | None = None):
        snap = self.g.snap
        a, b = snap.pt(*cur), snap.pt(*target)
        d = a.distance(b)
        step = mps * dt
        if d == 0:
            if st is not None:
                st.pop("_route", None)
            return list(target), True
        # On real maps, follow actual roadways (or footpaths in foot mode) at OSRM segment speeds.
        # Check this before `d <= step`, otherwise accelerated clocks (60x/120x) skip the route and teleport.
        if st is not None and not snap.raw.get("land") and d > 80:
            profile = "foot" if self.g.settings.get("travel_mode", "car") == "foot" else "driving"
            tkey = (profile, round(target[0], 4), round(target[1], 4))
            rt = st.get("_route")
            if not rt or rt["target"] != tkey:
                res = fetch_road_route(cur, target, profile=profile)
                rt = {"target": tkey, "pts": res[0], "durs": res[1], "idx": 0, "seg_t": 0.0} if res else None
                st["_route"] = rt
            if rt and rt["pts"]:
                pts, durs = rt["pts"], rt["durs"] if profile == "driving" else None
                if durs:
                    idx, seg_t, rem_s = rt["idx"], rt["seg_t"], dt
                    while idx < len(durs) and rem_s > 0:
                        need = durs[idx] - seg_t
                        if need <= rem_s:
                            rem_s -= need
                            idx += 1
                            seg_t = 0.0
                            st.setdefault("_via", []).append(list(pts[idx]))
                        else:
                            seg_t += rem_s
                            rem_s = 0.0
                    rt["idx"], rt["seg_t"] = idx, seg_t
                    if idx >= len(durs):
                        st.pop("_route", None)
                        return list(target), True
                    f = seg_t / durs[idx] if durs[idx] > 0 else 0.0
                    p0, p1 = pts[idx], pts[idx + 1]
                    return [p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f], False
                idx, rem = rt["idx"], step
                pos = list(cur)
                while idx < len(pts) and rem > 0:
                    pa, pb = snap.pt(*pos), snap.pt(*pts[idx])
                    seg = pa.distance(pb)
                    if seg <= rem:
                        rem -= seg
                        pos = list(pts[idx])
                        st.setdefault("_via", []).append(pos)
                        idx += 1
                    else:
                        f = rem / seg
                        pos = list(snap.ll(Point(pa.x + (pb.x - pa.x) * f, pa.y + (pb.y - pa.y) * f)))
                        rem = 0
                rt["idx"] = idx
                if idx >= len(pts):
                    st.pop("_route", None)
                    return list(target), True
                return pos, False
        if d <= step:
            if st is not None:
                st.pop("_route", None)
            return list(target), True
        f = step / d
        p = Point(a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f)
        return list(snap.ll(p)), False

    def step(self, now: float) -> None:
        g = self.g
        if g.phase != "playing":
            self.last_t = now
            return
        dt = 0 if self.last_t is None else min(120.0, max(0.0, now - self.last_t))
        self.last_t = now
        r = g.round
        if r is None or r.state == "over":
            self.state.clear()
            return
        bots = self.bot_teams()
        key = f"r{r.idx}"
        if r.hider in bots:
            self._hider(r, bots, now, dt, self.state.setdefault(key + r.hider, {}))
        for t in r.seekers:
            if t in bots:
                self._seeker(r, t, now, dt, self.state.setdefault(key + t, {}))

    # ------------------------------------------------------------------ hider
    def _hider(self, r, bots, now, dt, st):
        g, snap = self.g, self.g.snap
        tid = r.hider
        if "station" not in st:
            # stations whose zone reaches the play bounds; free-anchor modes have no survivors list
            in_play = g.survivors(g.base_region()) or list(snap.stations)
            # like a person, aim for a station reachable before the hiding period ends
            start = snap.pt(*r.hider_pos) if r.hider_pos else None
            reach = self.travel_mps * g.hiding_minutes() * 60 * REACH_MARGIN
            # everyone starts together: hiding there would let a person win by standing still
            near = 2 * g.zone_radius() if any(t not in bots for t in r.seekers) else -1
            reachable = [s for s in in_play if start is None or near < snap.station_pt[s].distance(start) <= reach]
            st["station"] = self.rng.choice(reachable or in_play)
            p = snap.station_pt[st["station"]]
            if g.free_anchor:
                # zone centre: a random point up to 2 km from a random station, inside the game area
                inner = snap.inner_boundary(g.zone_radius())
                area = g.play_geom()
                for _ in range(50):
                    q = Point(p.x + self.rng.uniform(-2000, 2000), p.y + self.rng.uniform(-2000, 2000))
                    if inner.contains(q) and area.covers(q):
                        p = q
                        break
                else:
                    if not area.covers(p):
                        p = area.representative_point()
                st["center"] = list(snap.ll(p))
            ang = self.rng.uniform(0, 2 * math.pi)
            rad = g.zone_radius() * self.rng.uniform(0.2, 0.8)
            st["spot"] = list(snap.ll(Point(p.x + rad * math.cos(ang), p.y + rad * math.sin(ang))))
            st["at_station"] = False
        # travel during hiding
        if r.state == "hiding" and r.endgame_t is None:
            s = snap.stations[st["station"]]
            goal = st.get("center") or [s["lon"], s["lat"]]
            if not st["at_station"]:
                pos, arrived = self._travel(tid, r.hider_pos, goal, self.travel_mps, dt, now, st)
                if arrived:
                    st["at_station"] = True
                    if g.free_anchor:
                        self._do(tid, {"type": "commit_station", "point": goal}, now)
                    else:
                        self._do(tid, {"type": "commit_station", "station": st["station"]}, now)
            else:
                pos, _ = self._move_toward(r.hider_pos, st["spot"], WALK_MPS, dt)
                self._do(tid, {"type": "set_position", "lon": pos[0], "lat": pos[1]}, now)
        # answer questions after a short think
        for a in list(r.asks.values()):
            if a["status"] != "open":
                continue
            st.setdefault("think", {}).setdefault(a["id"], now + self.rng.uniform(20, 120))
            if now < st["think"][a["id"]]:
                continue
            hand = r.hands[a["hand_key"]]
            veto = next((c for c in hand.cards if c["def"] == "veto"), None)
            if veto and self.rng.random() < 0.12:
                self._do(tid, {"type": "play", "uid": veto["uid"], "ask": a["id"]}, now)
            else:
                self._do(tid, {"type": "answer", "ask": a["id"]}, now)
        # keep the best cards from draws
        defs = g.defs()
        size = g.settings["size"]

        def value(c):
            d = defs[c["def"]]
            if d["type"] == "time_bonus":
                return 10 + d["minutes"][size]
            return 8 if d["type"] == "curse" else 6

        for h in r.hands.values():
            for p in list(h.pending):
                keep = sorted(p["cards"], key=value, reverse=True)[: p["keep"]]
                room = h.limit - len(h.cards)
                overflow = max(0, len(keep) - room)
                replace = [c["uid"] for c in sorted(h.cards, key=value)[:overflow]]
                self._do(tid, {"type": "keep", "draw": p["id"], "uids": [c["uid"] for c in keep], "replace": replace}, now)
            while len(h.cards) > h.limit:
                worst = min(h.cards, key=value)
                self._do(tid, {"type": "discard", "uids": [worst["uid"]]}, now)
        # accept proofs
        for c in r.curses.values():
            if c["status"] == "proof":
                self._do(tid, {"type": "curse_resolve", "curse": c["id"], "accept": True}, now)
        self._call_people(r, bots, now, st)
        # occasionally curse each hunting seeker: rolled per seeker, so a hand shared by several seekers
        # pressures each of them as often as a deck per seeker would
        if r.state != "seeking":
            return
        for target, m in list(r.matchups.items()):
            if m.end_t is not None or self.rng.random() >= min(1.0, dt / 600):
                continue
            h = r.hands[m.hand_key]
            curses = [c for c in h.cards if defs[c["def"]]["type"] == "curse"]
            if not curses:
                continue
            c = self.rng.choice(curses)
            d = defs[c["def"]]
            cmd = {"type": "play", "uid": c["uid"], "target": target, "cost_confirmed": True}
            k = d["cost"]["kind"]
            others = [x for x in h.cards if x["uid"] != c["uid"]]
            if k == "discard":
                if len(others) < d["cost"]["n"] + 1:
                    continue
                cmd["uids"] = [x["uid"] for x in sorted(others, key=value)[: d["cost"]["n"]]]
            elif k == "discard_hand":
                if len(others) > 2:
                    continue
            elif k == "discard_type":
                pays = [x for x in others if defs[x["def"]]["type"] == d["cost"]["type"]]
                if not pays:
                    continue
                cmd["uids"] = [min(pays, key=value)["uid"]]
            elif k == "discard_bonus_minutes":
                continue
            if d.get("effect") == "ban3":
                cats = {}
                for q in g.catalog():
                    cats.setdefault(q["category"], q["id"])
                cmd["bans"] = list(cats.values())[:3]
            self._do(tid, cmd, now)

    def _call_people(self, r, bots, now, st):
        """Only a hider can say who reached the zone and who found them, so a bot does it for people too."""
        center = self.g.zone_center(r)
        for team, m in list(r.matchups.items()):
            if team in bots or m.end_t is not None or center is None:
                continue
            pos, since = r.positions.get(team), st.setdefault("in_zone", {})
            if not pos or self.g.snap.pt(*pos).distance(center) > self.g.zone_radius():
                since.pop(team, None)
            elif r.endgame_t is None:
                self._do(r.hider, {"type": "enter_zone", "team": team}, now)
            elif now - since.setdefault(team, now) >= SEARCH_S:
                self._do(r.hider, {"type": "call", "team": team}, now)
                return

    # ------------------------------------------------------------------ seekers
    def _seeker(self, r, tid, now, dt, st):
        g, snap = self.g, self.g.snap
        m = r.matchups[tid]
        if m.end_t is not None or r.state != "seeking":
            return
        if g._global_pause(r):
            return
        pos = r.positions.get(tid)
        # curses: do the task after a while
        for c in r.curses.values():
            if c["target"] == tid and c["status"] == "active" and c.get("blocks"):
                st.setdefault("curse_done", {}).setdefault(c["id"], now + self.rng.uniform(300, 900))
                if now >= st["curse_done"][c["id"]]:
                    self._do(tid, {"type": "curse_proof", "curse": c["id"], "note": "done (simulated)"}, now)
        region = g.region(r, m.carve_key)
        survivors = region["stations"]
        # end game: search toward the hider
        if r.endgame_t is not None and r.hider_spot:
            if st.get("searching"):
                newpos, _ = self._move_toward(pos, r.hider_spot, SEARCH_MPS, dt)
                self._do(tid, {"type": "set_position", "lon": newpos[0], "lat": newpos[1]}, now)
                if snap.pt(*newpos).distance(snap.pt(*r.hider_spot)) <= 25:
                    self._do(tid, {"type": "found"}, now)
                return
        # free anchor (car / foot): head for the middle of what's left
        if g.free_anchor and region["geojson"].get("type") != "GeometryCollection":
            reg = snap.proj.to_m(sg.shape(region["geojson"]))
            if not reg.is_empty:
                goal = list(snap.ll(reg.representative_point()))
                newpos, arrived = self._travel(tid, pos, goal, self.travel_mps, dt, now, st)
                pos = newpos
                zone_area = math.pi * g.zone_radius() ** 2
                center = g.zone_center(r)
                if reg.area < 3 * zone_area and center is not None and snap.pt(*pos).distance(center) <= g.zone_radius():
                    st["searching"] = True
                    if r.endgame_t is None:
                        self._do(tid, {"type": "enter_zone"}, now)
                    return
        # travel toward the most central surviving station; once little is left, into what is left
        elif survivors:
            zone_area = math.pi * g.zone_radius() ** 2
            # Overlapping zones (bus stops a few hundred metres apart) keep several stations alive
            # long after the area is down to one zone, so area, not the count, says "go search".
            small = region["area_km2"] * 1e6 < 3 * zone_area
            if st.get("target") not in survivors or self.rng.random() < dt / 1800:
                reg_ll = sg.shape(region["geojson"]) if region["geojson"].get("type") != "GeometryCollection" else None
                if reg_ll is not None and not reg_ll.is_empty:
                    c = snap.proj.to_m(reg_ll).centroid
                    st["target"] = min(survivors, key=lambda s: snap.station_pt[s].distance(c))
                else:
                    st["target"] = self.rng.choice(survivors)
            ts = snap.stations[st["target"]]
            goal = [ts["lon"], ts["lat"]]
            if small:
                if st.get("goal_rev") != region["rev"]:
                    reg_ll = sg.shape(region["geojson"]) if region["geojson"].get("type") != "GeometryCollection" else None
                    if reg_ll is not None and not reg_ll.is_empty:
                        st["goal"] = list(snap.ll(snap.proj.to_m(reg_ll).representative_point()))
                    st["goal_rev"] = region["rev"]
                goal = st.get("goal") or goal
            newpos, arrived = self._travel(tid, pos, goal, self.travel_mps, dt, now, st)
            pos = newpos
            center = g.zone_center(r)
            in_zone = center is not None and snap.pt(*pos).distance(center) <= g.zone_radius()
            if (small and in_zone) or (arrived and len(survivors) <= 2 and r.commit and st["target"] == r.commit["station"]):
                st["searching"] = True
                if r.endgame_t is None:
                    self._do(tid, {"type": "enter_zone"}, now)
                return
        # ask a question when free, at most one every 3 game minutes
        if now - st.get("last_ask", -1e9) < 180:
            return
        rv_lock = m.lock_key in r.locks
        if rv_lock or g._blocked(r, tid, "questions"):
            return
        q = self._pick_question(r, m, region, pos, st)
        if q and self._do(tid, {"type": "ask", "qid": q, "pos": pos}, now):
            st["last_ask"] = now
            st.setdefault("asked_at", {})[q] = pos

    def _pick_question(self, r, m, region, pos, st):
        g, snap = self.g, self.g.snap
        book = r.books[m.book_key]
        cat = g.catalog()
        area_m2 = region["area_km2"] * 1e6
        radars = [q for q in cat if q["category"] == "radar" and q["distance"]]
        usable = [q for q in cat if q["id"] not in book["banned"]
                  and q["category"] in ("matching", "measuring", "radar", "tentacles")
                  and not (q["category"] == "radar" and q["distance"] is None)]
        unasked = [q for q in usable if not book["asked"].get(q["id"])]
        if not unasked:
            # A small question set (the Caltrain corridor has 17) runs out mid-hunt. People then
            # re-ask what depends on where they stand, from somewhere new, and pay the hider for it.
            here, asked_at = snap.pt(*pos), st.get("asked_at", {})
            moved = [q for q in usable if q["category"] in ("radar", "measuring", "tentacles")
                     and (q["id"] not in asked_at or here.distance(snap.pt(*asked_at[q["id"]])) >= g.zone_radius())]
            if not moved:
                return None
            fewest = min(book["asked"].get(q["id"], 0) for q in moved)
            unasked = [q for q in moved if book["asked"].get(q["id"], 0) == fewest]
        if self.rng.random() < 0.5 and radars:
            target_r = math.sqrt(max(area_m2, 1) / math.pi) * 0.8
            cands = [q for q in radars if q in unasked]
            if cands:
                return min(cands, key=lambda q: abs(q["distance"] - target_r))["id"]
        return self.rng.choice(unasked)["id"]
