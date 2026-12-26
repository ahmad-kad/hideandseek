"""Manual carves on a team's map, and the team's shared drawings."""
from __future__ import annotations

from .model import GameError, Round


class CarvingMixin:
    """Manual carves on a team's map, and the team's shared drawings. Mixed into `Game`."""

    def cmd_manual_carve(self, pid, cmd, now):
        r, m = self._require_seeker(pid)
        poly = cmd.get("polygon")
        if not poly:
            raise GameError("Draw a polygon")
        r.carves[m.carve_key].append({"manual": poly, "team": m.team})
        self._region_cache.pop(m.carve_key, None)

    def cmd_undo_carve(self, pid, cmd, now):
        r, m = self._require_seeker(pid)
        lst = r.carves[m.carve_key]
        for c in reversed(lst):
            if c.get("manual") and not c.get("undone"):
                c["undone"] = True
                self._region_cache.pop(m.carve_key, None)
                return
        raise GameError("Only manual carves can be undone; answers are facts")

    def region(self, r: Round, carve_key: str):
        n_carves = len(r.carves[carve_key])
        undone = sum(1 for c in r.carves[carve_key] if c.get("undone"))
        ck = (r.idx, carve_key, n_carves, undone, r.zone_mult)
        hit = self._region_cache.get(carve_key)
        if hit and hit[0] == ck:
            return hit[1]
        snap = self.snap
        reg = self.carved(r, carve_key)
        # Same round, zones and undos, only more answers: the map only shrank, so no station comes back.
        last = self.__dict__.setdefault("_last_survivors", {}).get(carve_key)
        grew = last is not None and last[0][:2] == ck[:2] and last[0][3:] == ck[3:] and last[0][2] <= n_carves
        st = self.survivors(reg, last[1] if grew else None)
        self._last_survivors[carve_key] = (ck, st)
        out = {"geojson": snap.geojson(reg), "area_km2": round(reg.area / 1e6, 2), "stations": st,
               "rev": f"{r.idx}|{carve_key}|{n_carves}|{undone}|{r.zone_mult}"}
        self._region_cache[carve_key] = (ck, out)
        return out

    def cmd_annotate(self, pid, cmd, now):
        """Team-shared drawings: {op: add, feature} | {op: remove, id} | {op: clear}."""
        r = self._round_playing()
        team = self.team_of(pid)
        if not team:
            raise GameError("Spectators can't draw")
        notes = r.notes.setdefault(team, [])
        op = cmd.get("op")
        if op == "add":
            f = cmd.get("feature") or {}
            if f.get("type") != "Feature" or not f.get("geometry"):
                raise GameError("Bad drawing")
            if len(notes) >= 300:
                raise GameError("Too many drawings; clear some")
            f = {"type": "Feature", "geometry": f["geometry"],
                 "properties": {**{k: v for k, v in (f.get("properties") or {}).items() if k in ("kind", "label", "color", "radius")},
                                "id": self._next("n"), "by": self.players[pid].name}}
            notes.append(f)
        elif op == "remove":
            r.notes[team] = [f for f in notes if f["properties"]["id"] != cmd.get("id")]
        elif op == "clear":
            r.notes[team] = []
        else:
            raise GameError("Unknown drawing op")
