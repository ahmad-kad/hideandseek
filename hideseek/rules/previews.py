"""Read-only planning aids: answer previews, thermometer aims and the question advisor."""
from __future__ import annotations

import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor, wait

from shapely.geometry import Point

from ..geo import overlay
from ..units import parse
from ..weather import WeatherError, validate as validate_weather
from .model import GameError, clean_point, clean_text

PREVIEW_SHAPE_PAD_M = 2000.0
# Spots sampled for the advisor's share estimates: about +-2 points of share, enough to rank questions.
ADVISE_SAMPLES = 600
THERMO_HEADINGS = 16      # compass directions a thermometer preview scores
# Separate from geo's GEOS pool, whose workers these preview tasks wait on.
_PREVIEW_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="preview")
PREVIEW_CACHE_SIZE = 128
_PREVIEW_LOCK = threading.Lock()
_ADVISE_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="advise")


class PreviewsMixin:
    """Read-only planning aids: answer previews, thermometer aims and the question advisor. Mixed into `Game`."""

    def preview(self, pid: str, qid: str, pos: list, extra: dict | None = None) -> dict:
        """What each possible answer would leave on *your* map. Uses only public map data."""
        snap = self.snap
        asked = extra or {}
        extra = {k: asked[k] for k in ("start", "weather") if asked.get(k)}
        before_ask = clean_text(asked.get("before_ask"))
        with self.lock:
            r = self.round
            q = self.q_by_id(qid)
            past = self._past_ask(pid, before_ask, qid)
            if past:
                extra = dict(past["extra"])       # as it was asked: its own distance, start and weather
            elif q["category"] == "radar" and q["distance"] is None:
                extra["distance"] = parse(clean_text(asked.get("distance")) or "1mi")
            if q.get("source") == "weather":
                try:
                    validate_weather(extra.get("weather"), q["kind"])
                except WeatherError as e:
                    raise GameError(f"No weather reading to preview: {e}") from e
            team = self.team_of(pid)
            rad = self.zone_radius()
            base_key = None
            if r and team in r.matchups:
                base_key = r.matchups[team].carve_key
            elif r and before_ask and before_ask in r.asks:
                base_key = r.asks[before_ask]["carve_key"]
            if r and base_key and base_key in r.carves:
                cons = list(r.carves[base_key])
                if before_ask:
                    trimmed = []
                    for c in cons:
                        if c.get("ask") == before_ask:
                            cons = trimmed
                            break
                        trimmed.append(c)
                base = self.carved(r, base_key, cons)
            else:
                base = self.base_region()
            full = self.base_region()
            if q["category"] == "thermometer":
                start = extra.get("start") or (r.thermo.get(team) if r else None)
                if not start:
                    raise GameError("Place a start point for the thermometer preview")
                extra["start"] = clean_point(start)
        pos = clean_point(pos)
        seeker = snap.pt(*pos)
        # The same preview from the same spot on the same map is common (switching between
        # questions, re-renders): keep recent results. The carved map is matched by identity
        # (held in the entry, so its id can't be reused) since a new answer makes a new one.
        key = (qid, round(pos[0], 6), round(pos[1], 6), json.dumps(extra, sort_keys=True, default=str),
               self.settings["units"])
        cache = self.__dict__.setdefault("_previews", {})
        with _PREVIEW_LOCK:                  # previews arrive on several server threads at once
            hit = cache.pop(key, None)
            if hit is not None and hit[0] is base:
                cache[key] = hit             # most recently used goes last
                return hit[1]
        res = self._preview(q, qid, base, full, seeker, extra, rad)
        with _PREVIEW_LOCK:
            cache[key] = (base, res)
            if len(cache) > PREVIEW_CACHE_SIZE:
                cache.pop(next(iter(cache)))
        return res

    def _past_ask(self, pid: str, ask_id: str, qid: str) -> dict | None:
        """The question being looked back at, unless it is a rival hunt's private one."""
        r = self.round
        a = r.asks.get(ask_id) if r else None
        mine = r.matchups.get(self.team_of(pid)) if r else None
        if not a or a["qid"] != qid or (mine and mine.carve_key != a["carve_key"]):
            return None
        return a

    def _preview(self, q: dict, qid: str, base, full, seeker, extra: dict, rad: float) -> dict:
        """Each outcome's `geojson` is what it leaves of `base` (your live map) and drives the counts;
        `cut` is the same answer over `full` (every zone in play), so the side an answer strikes out
        is drawn across the whole play area, ground already ruled out included."""
        snap = self.snap
        # Constraints are built for the full region: one built for `base` alone would be clipped
        # to base's box, and overlaying `full` with it would wrongly keep everything past that box.
        # the question's own shape is drawn a little past the map so its edges read naturally
        clip = snap.clip_box(full, pad=PREVIEW_SHAPE_PAD_M)
        outcomes = snap.outcomes(q, seeker, extra)
        if q["category"] == "measuring" and len(outcomes) > 1:
            # "closer" and "further" are independent buffers; build them side by side (GEOS frees the GIL)
            list(_PREVIEW_POOL.map(lambda o: snap.constraint(q, o[0], seeker, extra, rad, clip=clip, focus=full), outcomes))
        out = []
        for value, label in outcomes:
            res = snap.constraint(q, value, seeker, extra, rad, clip=clip, focus=full)
            if res is None:
                continue
            g, mode = res
            after = overlay(base, g, mode)
            cut = after if full is base else overlay(full, g, mode)
            out.append({"value": value, "label": label, "area_km2": round(after.area / 1e6, 2),
                        "stations": len(self.survivors(after)), "geojson": snap.geojson(after),
                        "cut": snap.geojson(cut)})
        shape = None
        if out and q["category"] in ("radar", "measuring", "matching", "tentacles", "thermometer", "weather"):
            first = snap.constraint(q, out[0]["value"], seeker, extra, rad, clip=clip, focus=full)
            if first:
                shape = snap.geojson(first[0] if clip else first[0].intersection(snap.world))
        return {"qid": qid, "label": q["label"], "category": q["category"], "prompt": q["prompt"],
                "base": {"area_km2": round(base.area / 1e6, 2), "stations": len(self.survivors(base))},
                "outcomes": out, "shape": shape, "seeker_side": snap.describe_seeker_side(q, seeker, self.settings["units"], extra),
                "reward": q["reward"]}

    def _advice_sample(self, team: str | None):
        """(the team's carved map, hider spots sampled over it): kept until the map changes."""
        r = self.round
        region = self.carved(r, r.matchups[team].carve_key) if r and team in r.matchups else self.base_region()
        cached = self.__dict__.get("_advise_sample")
        if cached and cached[0] is region:
            return region, cached[1]
        sample = self.snap.sample_points(region, n=ADVISE_SAMPLES, seed=self.seed)
        self._advise_sample = (region, sample)
        return region, sample

    def _require_advisor(self):
        if not self.settings.get("advisor"):
            raise GameError("Question suggestions are off in this lobby's rules")

    def thermo_aims(self, pid: str, qid: str, start: list) -> dict:
        """Where a thermometer could end, and how evenly each end splits *your* map: one end per
        compass heading at the card's distance, and on transit the first stop past that distance
        along each line through the nearest station (where a rider would actually get off).
        Public information only, like `advise`."""
        from ..poi.quality import bits, sampled_shares
        self._require_advisor()
        with self.lock:
            q = self.q_by_id(qid)
            if q["category"] != "thermometer" or not q.get("distance"):
                raise GameError("Not a thermometer card")
            _, sample = self._advice_sample(self.team_of(pid))
            area = self.play_geom()
            free_anchor = self.free_anchor
        snap = self.snap
        start = clean_point(start)
        a = snap.pt(*start)
        d = q["distance"]

        def option(end: Point, **info) -> dict:
            sh = sampled_shares(snap, q, end, sample, {"start": start}) or []
            hot = next((x for v, _, x in sh if v == "hotter"), 0.0)
            bearing = math.degrees(math.atan2(end.x - a.x, end.y - a.y)) % 360
            return {**info, "end": list(snap.ll(end)), "bearing": round(bearing, 1), "hotter": round(hot, 3),
                    "bits": round(bits([x for _, _, x in sh]), 3), "in_play": bool(area.covers(end))}

        turns = [math.radians(i * 360 / THERMO_HEADINGS) for i in range(THERMO_HEADINGS)]
        headings = [option(Point(a.x + d * math.sin(b), a.y + d * math.cos(b))) for b in turns]
        rides = []
        if not free_anchor and snap.station_pt:
            here = snap.nearest_station(a)
            for line in snap.lines.values():
                stops = line["stations"]
                if here not in stops:
                    continue
                i = stops.index(here)
                for step in (1, -1):
                    j = i + step
                    while 0 <= j < len(stops) and snap.station_pt[stops[j]].distance(a) < d:
                        j += step
                    if 0 <= j < len(stops):
                        sid = stops[j]
                        rides.append(option(snap.station_pt[sid], station=sid, name=snap.stations[sid]["name"],
                                            line=line["name"], km=round(snap.station_pt[sid].distance(a) / 1000, 2)))
            seen = set()
            rides = [x for x in sorted(rides, key=lambda x: -x["bits"]) if not (x["station"] in seen or seen.add(x["station"]))]
        pool = [x for x in rides + headings if x["in_play"]] or rides + headings
        return {"qid": qid, "start": start, "headings": headings, "rides": rides,
                "best": max(pool, key=lambda x: x["bits"]) if pool else None}

    def advise(self, pid: str, pos: list, limit: int = 6, budget_s: float = 6.0) -> dict:
        """Rank questions by how much their answer is expected to narrow *your* map from `pos`.

        Uses only public information (the team's own carved map and the frozen map data), never the
        hider's position. Score = expected bits: 1 bit halves the area whichever way it goes.
        """
        from ..poi.quality import bits, outcome_shares, sampled_shares

        self._require_advisor()
        snap = self.snap
        with self.lock:
            r = self.round
            team = self.team_of(pid)
            rad = self.zone_radius()
            region, sample = self._advice_sample(team)
            asked = {a["qid"] for a in (r.asks.values() if r else [])}
            thermo = r.thermo.get(team) if r else None
            catalog = self.catalog()
        pos = clean_point(pos)
        seeker = snap.pt(*pos)
        # Repeat taps from the same spot on the same map get the same ranking back instantly.
        result_key = (round(pos[0], 5), round(pos[1], 5), limit, frozenset(asked), json.dumps(thermo))
        last = self.__dict__.get("_advise_last")
        if last and last[0] is region and last[1] == result_key:
            return last[2]
        order = {"radar": 0, "matching": 1, "measuring": 2, "tentacles": 3, "thermometer": 4}
        qs = [q for q in catalog if q["category"] in order and not (q["category"] == "radar" and q["distance"] is None)
              and (q["category"] != "thermometer" or thermo)]
        qs.sort(key=lambda q: order[q["category"]])

        def shares(q):
            extra = {"start": thermo} if q["category"] == "thermometer" else {}
            try:
                sh = sampled_shares(snap, q, seeker, sample, extra)
                return sh if sh is not None else outcome_shares(snap, q, seeker, region, rad, extra)
            except Exception:  # noqa: BLE001 - one odd question shouldn't break the list
                return None

        # Questions are independent and their work is mostly numpy/GEOS, which free the GIL.
        jobs = [(q, _ADVISE_POOL.submit(shares, q)) for q in qs]
        done, late = wait([f for _, f in jobs], timeout=budget_s)
        for f in late:
            f.cancel()
        partial = bool(late)
        rows = []
        for q, f in jobs:
            sh = f.result() if f in done else None
            if not sh or len(sh) < 2:
                continue
            b = bits([x[2] for x in sh])
            draw = q["reward"][0]
            rows.append({"qid": q["id"], "label": q["label"], "category": q["category"], "prompt": q["prompt"],
                         "bits": round(b, 2), "bits_per_card": round(b / max(1, draw), 2), "asked": q["id"] in asked,
                         "custom": bool(q.get("custom")),
                         "outcomes": [{"value": v, "label": l, "share": round(x, 3),
                                       "area_km2": round(x * region.area / 1e6, 2)} for v, l, x in sh],
                         "worst_km2": round(max(x for _, _, x in sh) * region.area / 1e6, 2)})
        rows.sort(key=lambda x: (x["asked"], -x["bits"], x["worst_km2"]))
        res = {"area_km2": round(region.area / 1e6, 2), "best": rows[:limit], "checked": len(rows), "partial": partial}
        if not partial:
            self._advise_last = (region, result_key, res)
        return res

    def cmd_admin_skip(self, pid, cmd, now):
        """Sandbox only: jump the hiding period or intermission to now."""
        self._require_host(pid)
        if not self.sandbox:
            raise GameError("Sandbox only")
        r = self.round
        if r and r.state == "hiding":
            r.hide_end_t = now
        elif self.next_round_t is not None:
            self.next_round_t = now
